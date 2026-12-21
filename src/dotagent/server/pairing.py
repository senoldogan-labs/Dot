"""Pairing a phone (item 267): a short code, shown in Settings › Devices, that an app added to a phone's home screen
trades once for the access token. iOS gives such an app storage of its own, apart from Safari's, so the token that the
address of the QR code carried into Safari is not there, and nobody types a 43-character token on a phone.

A code is eight characters of Crockford's base32 (40 bits), good for ten minutes and for one use. A new code takes the
place of the one before. Wrong tries leave a live code good: repeated wrong tries back off the source and then the
whole daemon for a short while, so nobody can burn the owner's code (item 3679).
"""

import hmac
import secrets
from dataclasses import dataclass, field

# Crockford's base32: no I, L, O or U, so that what is read off a screen is typed back right.
ALPHABET: str = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_CHARS: int = 8
CODE_TTL_S: float = 600.0
# Wrong tries from one source, and from everyone together, before a short back-off; tries older than the window are
# forgotten.
CODE_TRIES: int = 5
GLOBAL_TRIES: int = 10
ATTEMPT_WINDOW_S: float = 300.0
BACKOFF_S: float = 60.0
GLOBAL_BACKOFF_S: float = 60.0
# What a person may type for a character of the alphabet, as Crockford's base32 reads it.
_READ_AS: dict[str, str] = {"O": "0", "I": "1", "L": "1"}
_LEFT_OUT: frozenset[str] = frozenset({" ", "-"})


@dataclass(frozen=True)
class PairingCode:
    """A code that is good until ``expires_at`` (seconds since the epoch)."""

    code: str
    expires_at: float


@dataclass(frozen=True)
class Redeemed:
    """What a try did: whether it matched, and the code that is still good after it (``None`` once there is none)."""

    matched: bool
    left: PairingCode | None


@dataclass
class Attempts:
    """Wrong-code tries kept in memory for one daemon: per source and in total, with a short back-off after each
    reaches its limit. A live code is never spent by a wrong try."""

    sources: dict[str, list[float]] = field(default_factory=dict)
    global_failures: list[float] = field(default_factory=list)
    source_until: dict[str, float] = field(default_factory=dict)
    global_until: float = 0.0

    def _prune(self, now: float) -> None:
        cutoff: float = now - ATTEMPT_WINDOW_S
        for source in list(self.sources):
            recent: list[float] = [at for at in self.sources[source] if at > cutoff]
            if recent:
                self.sources[source] = recent
            else:
                del self.sources[source]
        self.global_failures = [at for at in self.global_failures if at > cutoff]
        for source in list(self.source_until):
            if self.source_until[source] <= now:
                del self.source_until[source]

    def wait(self, source: str, now: float) -> float:
        """Seconds until ``source`` may try again; 0.0 when it may try now."""
        self._prune(now)
        return max(0.0, self.source_until.get(source, 0.0) - now, self.global_until - now)

    def wrong(self, source: str, now: float) -> bool:
        """Record a wrong try; return ``True`` when tries piled up and the owner must be told."""
        self._prune(now)
        self.sources.setdefault(source, []).append(now)
        self.global_failures.append(now)
        warn: bool = False
        if len(self.sources[source]) >= CODE_TRIES:
            self.sources[source] = []
            self.source_until[source] = now + BACKOFF_S
            warn = True
        if len(self.global_failures) >= GLOBAL_TRIES:
            self.global_failures = []
            self.global_until = now + GLOBAL_BACKOFF_S
            warn = True
        return warn

    def matched(self, source: str) -> None:
        """Forget this source's recent wrong tries after its code worked."""
        self.sources.pop(source, None)
        self.source_until.pop(source, None)


def new_code(now: float) -> PairingCode:
    """A new code, good for :data:`CODE_TTL_S` from ``now``."""
    return PairingCode(
        code="".join(secrets.choice(ALPHABET) for _ in range(CODE_CHARS)),
        expires_at=now + CODE_TTL_S,
    )


def shown_code(code: PairingCode) -> str:
    """The code as Settings shows it, in two groups of four: ``7KQ2-M9XD``."""
    half: int = CODE_CHARS // 2
    return f"{code.code[:half]}-{code.code[half:]}"


def typed_code(text: str) -> str:
    """What a person typed, as the alphabet writes it: in upper case, without spaces or dashes, O as 0, I and L as 1."""
    return "".join(_READ_AS.get(char, char) for char in text.upper() if char not in _LEFT_OUT)


def try_source(forwarded: str | None, peer: str | None) -> str:
    """Where a pairing try came from, for its back-off: the last hop of ``X-Forwarded-For`` when the header is there,
    else the peer's address, and ``"unknown"`` when neither names one. The last hop is the one the nearest proxy wrote,
    so this is sound only behind ``tailscale serve`` on the loopback address (docs/phone.md): a client that reaches the
    daemon directly writes that hop itself and picks its own bucket, which the daemon-wide back-off still bounds. Cut to
    64 characters."""
    if forwarded:
        return forwarded.rsplit(",", 1)[-1].strip()[:64] or "unknown"
    return peer or "unknown"


def redeem(current: PairingCode | None, typed: str, now: float) -> Redeemed:
    """Try ``typed`` against the code that is good, if any: a match uses the code up; a wrong try leaves it good."""
    if current is None or now >= current.expires_at:
        return Redeemed(matched=False, left=None)
    if hmac.compare_digest(typed_code(typed).encode("utf-8"), current.code.encode("ascii")):
        return Redeemed(matched=True, left=None)
    return Redeemed(matched=False, left=current)
