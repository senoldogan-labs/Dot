"""Item 4254: which batches of words a phone that draws none is still sent. The one stream of ``test_thread_sync.py``
holds the rule end to end; here are the turns of it that a scripted run does not take."""

import pytest

from dotagent.core.types import JsonObject
from dotagent.server.live_words import WordSigns
from dotagent.store.models import EventRecord


def _event(kind: str, data: JsonObject) -> EventRecord:
    return EventRecord(id=0, run_id="run_a", ts=1.0, kind=kind, data=data)


def _batch(kind: str, text: str) -> EventRecord:
    return _event("delta", {"step": 1, "kind": kind, "text": text})


def _sent(signs: WordSigns, *events: EventRecord) -> list[bool]:
    return [signs.sends(event) for event in events]


def test_what_says_which_came_last_goes_and_what_only_adds_to_it_does_not() -> None:
    signs: WordSigns = WordSigns()
    long: str = "Şimdi takvimi okuyorum. " * 3
    # The second batch of words is past the mascot's length, so the third brings nothing new; thinking after words does.
    assert _sent(signs, *(_batch("text", long) for _ in range(3))) == [True, False, False]
    assert _sent(signs, _batch("thinking", "Hm"), _batch("thinking", "so")) == [True, False]


def test_signs_alone_may_or_may_not_count_as_words_so_they_go_on_being_sent() -> None:
    signs: WordSigns = WordSigns()
    words: EventRecord = _batch("text", "Şimdi takvimi okuyorum. " * 3)
    assert _sent(signs, words, _batch("thinking", "—"), _batch("thinking", "—")) == [True, True, True]
    assert _sent(signs, _batch("thinking", "so"), _batch("thinking", "—")) == [True, False], "a letter settles it"


@pytest.mark.parametrize("between", ["a stored event", "a reset", "events dropped by the bus"])
def test_the_first_batch_after_the_phone_forgot_the_words_goes(between: str) -> None:
    signs: WordSigns = WordSigns()
    assert _sent(signs, _batch("thinking", "Hm"), _batch("thinking", "so")) == [True, False]
    if between == "a stored event":
        assert signs.sends(_event("tool_result", {"call_id": "a"}))
    elif between == "a reset":
        assert signs.sends(_event("delta", {"step": 1, "kind": "reset", "text": ""}))
    else:
        signs.forget()
    assert _sent(signs, _batch("thinking", "and"), _batch("thinking", "on")) == [True, False]
