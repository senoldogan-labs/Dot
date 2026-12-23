"""How many bytes the body of a model call came to (item 3654): a connector notes it as it sends, the router reads it
for the call's record. Only the number is kept."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass


@dataclass(slots=True)
class SentSize:
    """The bytes of the last body sent for a call; ``None`` until one is."""

    bytes: int | None


_SENT: ContextVar[SentSize | None] = ContextVar("sent_size", default=None)


def note_sent(body: str) -> None:
    """Note ``body`` as what the call under way sends. A retry sends the same body again, and counts once."""
    size: SentSize | None = _SENT.get()
    if size is not None:
        size.bytes = len(body.encode("utf-8"))


@contextmanager
def noted_in(size: SentSize) -> Generator[None]:
    """What is sent inside the block is noted in ``size``."""
    token: Token[SentSize | None] = _SENT.set(size)
    try:
        yield
    finally:
        _SENT.reset(token)
