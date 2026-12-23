"""The phone's outbox waits out the daemon's one 409 that passes with time, a message being sent already (item 1523),
and it knows it by the daemon's own words: a daemon that changed them would make the outbox refuse every message whose
reply was lost."""

from pathlib import Path

import pytest

_ROOT: Path = Path(__file__).resolve().parents[2]
_OUTBOX: Path = _ROOT / "ios" / "DotEngine" / "Sources" / "DotEngine" / "Outbox"
_WORDS: str = "the message is being sent already"


@pytest.mark.parametrize("reader", ["DeliveryVerdict.swift", "ShareInbox.swift"])
def test_the_outbox_and_the_daemon_say_the_same_words_for_a_message_that_is_being_sent(reader: str) -> None:
    daemon: str = (_ROOT / "src" / "dotagent" / "server" / "sending.py").read_text(encoding="utf-8")
    assert f'"{_WORDS}"' in daemon
    assert f'"{_WORDS.removeprefix("the message is ")}"' in (_OUTBOX / reader).read_text(encoding="utf-8")
