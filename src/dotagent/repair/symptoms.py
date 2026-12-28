"""What the owner had to put up with, read from a run's own record (item 4379): the same card asked again and again, a
long wait they had to end themselves, and a password asked for in words where a card was there for it. None of these is
an error of a tool or of the daemon, so the book of problems saw none of them: on 2026-12-28 the owner met eleven cards
of one kind and a wait of 22 minutes, and told Dot's makers themselves."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence

from dotagent.store.models import EventRecord

# The cards of one kind in one run that are too many.
SAME_CARDS: int = 3
# How long a wait that the owner ended had gone on, to be worth telling.
LONG_WAIT_S: float = 600.0
# The kinds of a run's events the symptoms are read from.
SYMPTOM_EVENTS: tuple[str, ...] = ("tool_result", "approval_requested")
_WAIT_TOOL: str = "wait_until"
_SECRET_TOOL: str = "ask_secret"
# The starts of what a wait says when the owner ended it: with the X on its row, or by writing.
_ENDED_BY_OWNER: tuple[str, ...] = ("The owner ended the wait", "The owner wrote while you waited")
# Cards that are asked each time by design: a question, a secret, and a payment, which every mode asks.
_ALWAYS_ASKED: frozenset[str] = frozenset({"ask_user", _SECRET_TOOL})
_SECRET: str = (
    r"(?:password|passphrase|passcode|(?:api|secret|access) (?:key|token)|(?:verification|one-time|security|login) code"
    r"|şifre\w*|parola\w*|(?:api|gizli|erişim) anahtar\w*|(?:doğrulama|güvenlik|onay|sms) kod\w*)"
)
# A request to hand the secret over in the chat, in one sentence: the English verb stands before it, the Turkish after.
_ASKED_IN_WORDS: re.Pattern[str] = re.compile(
    r"(?i)\b(?:send|give|tell|share|paste|provide|write|reply with|what(?:'s| is))\b[^.!?\n]{0,40}\b"
    + _SECRET
    + r"\b|\b"
    + _SECRET
    + r"\b[^.!?\n]{0,40}\b(?:yaz|yazın|yazar mısın|gönder|gönderin|gönderir misin|paylaş|paylaşın|paylaşır mısın"
    r"|söyle|söyleyin|söyler misin|ilet|iletin|iletir misin|ver|verin|verir misin|nedir)\b"
)


# Words that make such a sentence a warning, or say where the secret goes instead of the chat (a file, a page).
_NOT_A_REQUEST: re.Pattern[str] = re.compile(
    r"\b(?:never|not|cannot|\w+n't|avoid|without)\s+(?:(?!(?:until|unless|before|so)\b)\w+\s+){0,3}(?:send|sending|giv(?:e|ing)|tell|shar(?:e|ing)|past(?:e|ing)|writ(?:e|ing)|provide)"
    r"|\binto\s+(?!(?:this|the|our) chat\b)|\.env\b|\b(?:asla|sakın|dosyasına|sayfasına|ayarlara)\b",
    re.IGNORECASE,
)
_SENTENCES: re.Pattern[str] = re.compile(r"[.!?](?:\s|$)|\n")


def _card_kind(event: EventRecord) -> str | None:
    """What a card asks, without what differs between two of a kind; ``None`` for one that is always asked."""
    tool: object = event.data.get("tool")
    args: object = event.data.get("args")
    if not isinstance(tool, str) or tool in _ALWAYS_ASKED or not isinstance(args, dict):
        return None
    flags: object = args.get("flags")
    named: list[str] = sorted(str(flag) for flag in flags) if isinstance(flags, list) else []
    if "financial" in named:
        return None
    return f"{tool} ({', '.join([str(args.get('kind') or 'step'), *named])})"


def _owner_ended(event: EventRecord) -> float | None:
    """The seconds of a long wait the owner ended, ``None`` for any other result."""
    text: object = event.data.get("text")
    seconds: object = event.data.get("ran_s")
    if event.data.get("tool") != _WAIT_TOOL or not isinstance(text, str) or not isinstance(seconds, (int, float)):
        return None
    return float(seconds) if text.startswith(_ENDED_BY_OWNER) and seconds >= LONG_WAIT_S else None


def asked_in_words(answer: str) -> bool:
    """Whether an answer asks the owner to write a password, a key or a code in the chat."""
    return any(
        _ASKED_IN_WORDS.search(said) is not None and _NOT_A_REQUEST.search(said) is None
        for said in _SENTENCES.split(answer.replace("’", "'"))
    )


def symptoms(events: Sequence[EventRecord], answer: str, helper: bool) -> tuple[tuple[str, str], ...]:
    """The symptoms the ``events`` of a run and its ``answer`` show: each problem's words, and what it was here. A
    ``helper`` answers the run that asked, not the owner, so its answer asks them nothing."""
    found: list[tuple[str, str]] = []
    cards: Counter[str] = Counter(kind for kind in map(_card_kind, _of(events, "approval_requested")) if kind)
    for kind, times in cards.items():
        if times >= SAME_CARDS:
            found.append((f"asked the same again and again: {kind}", f"{times} cards of one kind"))
    waits: list[float] = [seconds for seconds in map(_owner_ended, _of(events, "tool_result")) if seconds is not None]
    if waits:
        found.append(("a long wait that the owner had to end", f"{round(max(waits) / 60)} minutes"))
    called: bool = any(event.data.get("tool") == _SECRET_TOOL for event in _of(events, "tool_result"))
    if not called and not helper and asked_in_words(answer):
        found.append(("a password, a key or a code asked for in words, with no card", "the answer asks for it"))
    return tuple(found)


def _of(events: Iterable[EventRecord], kind: str) -> Iterable[EventRecord]:
    return (event for event in events if event.kind == kind)
