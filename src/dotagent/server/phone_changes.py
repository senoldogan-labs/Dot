"""The limit on what a paired phone changes of the secrets Dot holds, shared by the routes of the AI services' keys
(item 2054) and of the connected apps (item 4010): each phone has at most :data:`PHONE_CHANGES` changes of a kind in
:data:`PHONE_CHANGES_WINDOW_S`, so a phone that was taken cannot flood the owner with tells or churn what Dot holds.
The installation's token has no such limit. Each route counts its own kind and tells the owner in its own words."""

import time
from dataclasses import dataclass, field

from starlette.requests import Request

from dotagent.core.errors import TooManyRequests
from dotagent.server.guard import PHONE_STATE
from dotagent.server.phones import Phone

PHONE_CHANGES: int = 5
PHONE_CHANGES_WINDOW_S: float = 600.0


def wait_left(times: tuple[float, ...], now: float, most: int, window_s: float) -> float:
    """The seconds until one more request fits when ``times`` were made and at most ``most`` fit in ``window_s``: 0.0
    when it fits now."""
    recent: list[float] = [at for at in times if now - at < window_s]
    if len(recent) < most:
        return 0.0
    return window_s - (now - min(recent))


def recent_times(times: tuple[float, ...], now: float, window_s: float) -> tuple[float, ...]:
    """``times`` still inside ``window_s`` before ``now``, with ``now`` added: what a limit remembers of a request it
    let through."""
    return (*(at for at in times if now - at < window_s), now)


def phone_label(phones: list[Phone], phone_id: str) -> str:
    """The name of the listed phone ``phone_id`` as its pairing gave it ("iPhone"), else its id."""
    for phone in phones:
        if phone.id == phone_id:
            return phone.name
    return phone_id


def phone_of(http: Request) -> str | None:
    """The id of the phone whose key made ``http``, ``None`` for the installation's token."""
    phone: object = getattr(http.state, PHONE_STATE, None)
    return phone if isinstance(phone, str) else None


@dataclass
class PhoneLimit:
    """When each phone (or a phone and one thing it asks for) was last let through: at most ``most`` in ``window_s``.
    Held by the daemon while it runs. A caller that changes a file asks and counts under its own lock, so that changes
    sent at once are counted one after the other."""

    most: int
    window_s: float
    # What a refused phone is told it may do, after "a phone may".
    what: str
    times: dict[str, tuple[float, ...]] = field(default_factory=dict)

    def refuse_past(self, who: str) -> None:
        """Refuse with 429 a request of ``who`` past ``most`` in ``window_s``."""
        wait: float = wait_left(self.times.get(who, ()), time.time(), self.most, self.window_s)
        if wait > 0.0:
            raise TooManyRequests(
                f"a phone may {self.what}: try again in a moment",
                {"retry_after_s": round(wait, 1), "most": self.most},
            )

    def count(self, who: str) -> None:
        """Remember a request of ``who`` that its limit let through and that did what it asked."""
        self.times[who] = recent_times(self.times.get(who, ()), time.time(), self.window_s)
