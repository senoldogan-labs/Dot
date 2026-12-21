"""Private references to typed words in a steer event. The sidecar holds no copy of an owner's words."""

from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from re import fullmatch
from typing import TYPE_CHECKING

from dotagent.core.errors import StoreError
from dotagent.core.secret_forms import held_forms
from dotagent.core.text import KNOWN_SECRET_MIN_CHARS, redact_known, redact_secrets

if TYPE_CHECKING:
    from dotagent.agent.attachments import UserInput

PREFIX = "steer-source:v1:"
# A missing sidecar (old writer) and an unrepresentable source are both unknown, not "no instruction".
_UNKNOWN = "?"
_NO_OWNER_WORDS = "-"
_MASK = "***"


class _InvalidReference(StoreError):
    """A single stored reference does not describe its event."""


@dataclass(frozen=True)
class SteerSource:
    event_id: int
    words: str | None


def _typed(sent: "UserInput") -> str | None:
    from dotagent.agent.owner_words import ANSWER_MARK

    if not sent.owners_own() or sent.of_peer or sent.taints or sent.helper_run_id or sent.reported or sent.work_report:
        return ""
    if sent.task_result or not sent.said:
        return ""
    if sent.answers_question:
        # The answer constructor prepends this fixed label to the typed part, not to the public event's text.
        return sent.said.removeprefix(ANSWER_MARK) if sent.said.startswith(ANSWER_MARK) else None
    return sent.said


def prepare(sent: "UserInput", known: Sequence[str]) -> tuple[str, str | None]:
    """The expected masked words are transient: only the reference goes to disk."""
    typed = _typed(sent)
    if typed is None:
        return _UNKNOWN, None
    if not typed:
        return _NO_OWNER_WORDS, ""
    safe = redact_known(typed, known)
    return _location(sent.text, typed, safe, known), safe


def _location(text: str, typed: str, safe: str, known: Sequence[str]) -> str:
    """Keep offsets only for a unique typed span and each distinct held form actually replaced."""
    start = text.find(typed)
    if start < 0 or text.find(typed, start + 1) >= 0:
        return _UNKNOWN
    digest = sha256(safe.encode()).hexdigest()
    if safe == typed:
        return f"{digest} {start}:{start + len(typed)}"
    current = typed
    offsets = [f"{start}:{start + len(typed)}"]
    # Coordinates are for the text at this step: later forms may overlap a preceding replacement.
    for form in held_forms(known, KNOWN_SECRET_MIN_CHARS):
        here = current.find(form)
        if here >= 0:
            offsets.append(f"{here}:{here + len(form)}")
            current = current.replace(form, _MASK)
    return " ".join((digest, "patterns" if current != safe else "held", *offsets))


def bind(run_id: str, event_id: int, location: str) -> str:
    return f"{run_id}:{event_id}\n{location}"


def read_words(run_id: str, event_id: int, public_text: str, saved: str | None) -> str | None:
    if saved is None:
        return None
    key, _, stored = saved.partition("\n")
    if key != f"{run_id}:{event_id}":
        raise StoreError("stored owner-word reference names a different event", {})
    if stored == _UNKNOWN:
        return None
    if stored == _NO_OWNER_WORDS:
        return ""
    digest, *offsets = stored.split(" ")
    if not offsets or fullmatch("[0-9a-f]{64}", digest) is None:
        raise _InvalidReference("stored owner-word reference has invalid shape", {})
    # Original v1 receipts are survivor intervals. Never replay them as substitutions.
    safe = _replay(public_text, offsets) if offsets[0] in ("held", "patterns") else _survivors(public_text, offsets)
    if sha256(safe.encode()).hexdigest() != digest:
        if offsets[0] == "patterns":
            # The rule that masked the text at intake may have changed. Never return the new reconstruction.
            return None
        raise _InvalidReference("stored owner-word reference no longer matches its event", {})
    return safe


def checked_binding(run_id: str, event_id: int, text: str, location: str, expected: str | None) -> str:
    """Only publish a known reference if the same reader can reconstruct it from this event."""
    candidate = bind(run_id, event_id, location)
    try:
        words = read_words(run_id, event_id, text, candidate)
    except _InvalidReference:
        words = None
    return candidate if words is not None and words == expected else bind(run_id, event_id, _UNKNOWN)


def _bounds(offset: str, minimum: int, maximum: int) -> tuple[int, int]:
    try:
        start, end = (int(value) for value in offset.split(":"))
    except ValueError:
        raise _InvalidReference("stored owner-word reference has invalid offsets", {}) from None
    if not minimum <= start <= end <= maximum:
        raise _InvalidReference("stored owner-word reference has invalid offsets", {})
    return start, end


def _survivors(text: str, offsets: list[str]) -> str:
    pieces: list[str] = []
    end = 0
    for offset in offsets:
        start, end = _bounds(offset, end, len(text))
        pieces.append(text[start:end])
    return _MASK.join(pieces)


def _replay(text: str, offsets: list[str]) -> str:
    if len(offsets) < 2:
        raise _InvalidReference("stored owner-word reference has invalid offsets", {})
    start, end = _bounds(offsets[1], 0, len(text))
    current = text[start:end]
    for offset in offsets[2:]:
        start, end = _bounds(offset, 0, len(current))
        if end - start < KNOWN_SECRET_MIN_CHARS:
            raise _InvalidReference("stored owner-word reference has invalid offsets", {})
        current = current.replace(current[start:end], _MASK)
    return redact_secrets(current) if offsets[0] == "patterns" else current
