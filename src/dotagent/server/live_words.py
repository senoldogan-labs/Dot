"""Which batches of the words being written (``delta``) a chat's stream sends a phone that says it draws none
(:data:`LIVE_WORDS_HEADER`, item 4254): those that change what it shows without them. It shows that words or thinking
are there (its work line and live view), which of the two came last (its wait line, once the model is asked again), and
that the words are past the mascot's length (``mascotState``). Any other event of the run may take that back on the
phone, so the first batch after one goes too. A client that says nothing is sent every batch.

A header, not a query field: a Mac from before it ignores a header and refuses a query field it does not know.
"""

from dataclasses import dataclass

from pydantic import JsonValue

from dotagent.core.types import JsonObject
from dotagent.events import DELTA_EVENT
from dotagent.store.models import EventRecord

LIVE_WORDS_HEADER: str = "X-Dot-Live-Words"
NO_LIVE_WORDS: str = "off"
# The mascot says "writing" once the words being written are longer than this (``mascotState``, DotEngine).
_MASCOT_CHARS: int = 40
# Below U+0300 these can be part of the character before them: a line feed's carriage return, and the signs a joiner
# (U+200D) makes one picture of.
_MAY_JOIN: str = "\r\u00a9\u00ae"


@dataclass(frozen=True)
class HeldSigns:
    """What the phone holds of a run's step since the run's last other event: the ``kinds`` it got text of, the kind of
    the ``newest`` text with a letter or a digit ("" when that is not sure), and how many characters of words, up to
    past the mascot's length."""

    step: JsonValue
    kinds: frozenset[str]
    newest: str
    length: int


def _surely_characters(text: str) -> int:
    """At least this many characters of ``text`` as the phone counts them (grapheme clusters). Emoji, marks and scripts
    past U+0300 are not counted, so their words go on being sent."""
    return sum(char < "\u0300" and char not in _MAY_JOIN for char in text)


def _surely_blank(text: str) -> bool:
    return not text.strip(" \t\r\n")


def _newest_after(before: str, kind: str, text: str) -> str:
    """The kind of the phone's newest text that is not blank. A letter or a digit is no blank to the phone; of other
    signs only those of :func:`_surely_blank` are blanks for sure, and any other may or may not count there."""
    if any(char.isalnum() for char in text):
        return kind
    if _surely_blank(text) or before == kind:
        return before
    return ""


def signs_after(held: HeldSigns | None, delta: JsonObject) -> HeldSigns | None:
    """What the phone holds once the batch ``delta`` reached it, or ``None`` when it would change nothing the phone
    shows and is left out. ``held`` is ``None`` when the batch is the first since another event of its run."""
    step: JsonValue = delta.get("step")
    kind: JsonValue = delta.get("kind")
    text: JsonValue = delta.get("text")
    empty: HeldSigns = HeldSigns(step=step, kinds=frozenset(), newest="", length=0)
    before: HeldSigns | None = held if held is not None and held.step == step else None
    base: HeldSigns = empty if before is None else before
    if kind == "reset":
        return empty
    if not isinstance(kind, str) or not isinstance(text, str) or not text:
        # No model writes such a batch: it goes, as nothing here says what the phone makes of it.
        return base
    counted: bool = kind == "text" and base.length <= _MASCOT_CHARS
    after: HeldSigns = HeldSigns(
        step=step,
        kinds=base.kinds | {kind},
        newest=_newest_after(base.newest, kind, text),
        length=base.length + _surely_characters(text) if counted else base.length,
    )
    unsure: bool = not after.newest and not _surely_blank(text)
    return after if counted or unsure or before is None or after != base else None


class WordSigns:
    """One stream of a phone that draws no words: what it holds of each followed run (:func:`signs_after`)."""

    def __init__(self) -> None:
        self._held: dict[str, HeldSigns] = {}

    def sends(self, event: EventRecord) -> bool:
        """Whether ``event``, a followed run's, goes out. Every event but a batch of words does."""
        if event.kind != DELTA_EVENT:
            self._held.pop(event.run_id, None)
            return True
        after: HeldSigns | None = signs_after(self._held.get(event.run_id), event.data)
        if after is None:
            return False
        self._held[event.run_id] = after
        return True

    def forget(self) -> None:
        """Events the stream did not ask about went out: the next batch of every run is a first one."""
        self._held.clear()


def signs_for(said: str | None) -> WordSigns | None:
    """The rule of one stream, from what its client said in :data:`LIVE_WORDS_HEADER`; ``None``, every batch goes."""
    return WordSigns() if said == NO_LIVE_WORDS else None
