"""A human check Dot could not pass, left to the owner on a card (item 4080).

The run does not wait for it: the check becomes a step kept for the owner (item 482), one for each site in a chat, and
the run goes on with what does not need that page. Their yes says that they are ready to pass it now. The run it
reaches, at work in the chat or started for it, opens the page in a plain window (``browser_handoff``), where they pass
the check themselves; no window opens before that yes. Everything here is pure: the gate keeps the card
(:meth:`dotagent.agent.gate.RunGate.leave_check`) and the manager carries the yes."""

import hashlib
import re
from collections.abc import Mapping, Sequence
from typing import Literal
from urllib.parse import SplitResult, unquote_plus, urlsplit, urlunsplit

from pydantic import JsonValue

from dotagent.core.secret_fields import secret_field
from dotagent.core.text import redact_known
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.policy.payment_allow import card_host

# The tool that presses a check, whose answer says whether the check still stands.
CAPTCHA_TOOL: str = "browser_captcha"
# The tool that leaves the card, and that opens the window once the owner is ready.
HANDOFF_TOOL: str = "browser_handoff"
# The mark of such a card in its args, which the phone draws it by.
CHECK_KEY: str = "human_check"
# How long the owner's "I'm ready" opens a window. A run that comes to it later, after a long step, leaves a new card: a
# window nobody waits for would hold Dot's browser for its whole time.
READY_TTL_S: float = 900.0
# Where the names and values of an address part, those of an address within a value among them, and one that signs in: a
# name, and often a password, before its host, however many strokes stand before them.
_PARTS: re.Pattern[str] = re.compile(r"[?&#;]")
_SIGNS_IN: re.Pattern[str] = re.compile(r"[:/\\][^/\\?&#]+@")
# Names in an address that hold a secret there and mean something else in other places: the code and the state of a
# sign-in, the signature of a link.
_SIGNED_NAME: re.Pattern[str] = re.compile(
    r"(?i)(?:^|[-_.])(?:code|state|key|sig|signature|hash|hmac|ticket|nonce|jwt|sid|credential|assertion"
    r"|saml(?:request|response)|invite|invitation|otp)$"
)
# A piece that nobody wrote: sixteen letters and digits in one, three of each at least, as a reset link's is.
_RANDOM: re.Pattern[str] = re.compile(r"(?=(?:[0-9]*[A-Za-z]){3})(?=(?:[A-Za-z]*[0-9]){3})[A-Za-z0-9]{16,}")
# The page Google asks its check on, which it knows by the long value it gave its address.
_ASKS_BY_ADDRESS: re.Pattern[str] = re.compile(r"https://(?:www\.)?google\.[a-z.]{2,6}/sorry/")
# How often the words of an address are decoded at most: one within a value is encoded once more each time.
_DECODED: int = 5


class CheckToPass(FrozenModel):
    """The check of the page at ``url``. ``challenge`` is the title of a page that is nothing but the check (a
    Cloudflare challenge page), as Dot's browser showed it; ``None`` for a check inside a page, whose title says
    nothing of whether it was passed."""

    url: str
    challenge: str | None

    @property
    def host(self) -> str:
        return host_of_check(self.url)


class LeftCheck(FrozenModel):
    """What leaving a check to the owner came to: ``left`` on a new card, ``waits`` on the one its site has already,
    ``skipped`` by them in this chat, or ``unkept``: nobody is asked for this run, or too many steps wait."""

    how: Literal["left", "waits", "skipped", "unkept"]
    approval_id: str | None


def host_of_check(url: str) -> str:
    """The site a check is kept and allowed by, and the card names, in the ASCII form that shows a look-alike name for
    what it is; the address itself when it names no host."""
    return card_host(url) or urlsplit(url).hostname or url


def check_address(url: str, known: Sequence[str]) -> str:
    """The address a check is left with, which its card, the events and the run read and its window opens: ``url``
    without its fragment and the name and password it may sign in with, without its query when that may hold a secret (a
    reset link's token) or holds one of ``known``, and the site's first page when its path does. A check is its site's,
    so it can be passed there too."""
    parts: SplitResult = urlsplit(url)
    port: str = parts.netloc.rpartition("@")[2].removeprefix(f"[{parts.hostname}]").partition(":")[2]
    host: str = host_of_check(url)
    site: str = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
    whole: str = urlunsplit((parts.scheme, site, parts.path, parts.query, ""))
    bare: str = urlunsplit((parts.scheme, site, parts.path, "", ""))
    asks: bool = _ASKS_BY_ADDRESS.match(bare) is not None
    fits: tuple[str, ...] = (bare,) if _may_hold_a_secret(parts.query, asks) else (whole, bare)
    for address in fits if _RANDOM.search(unquote_plus(parts.path)) is None else ():
        if redact_known(address, known) == address:
            return address
    return urlunsplit((parts.scheme, site, "/", "", ""))


def _may_hold_a_secret(query: str, asks: bool) -> bool:
    """Whether the ``query`` of an address names a secret, holds a value nobody wrote (which a page that ``asks`` its
    check by one needs) or signs in, in an address within a value too (a sign-in's ``next``). A page can put anything
    there: what is still encoded after :data:`_DECODED` times is taken for a secret."""
    said: str = query
    for _ in range(_DECODED):
        plain: str = unquote_plus(said)
        if plain == said:
            given = [part.partition("=") for part in _PARTS.split(said)]
            named: bool = any(secret_field(name, value) or _SIGNED_NAME.search(name) for name, _, value in given)
            return named or _SIGNS_IN.search(said) is not None or (not asks and _RANDOM.search(said) is not None)
        said = plain
    return True


def check_digest(host: str) -> str:
    """The fingerprint that keeps one card for a site in a chat."""
    return hashlib.blake2b(f"{CHECK_KEY}\n{host}".encode(), digest_size=16).hexdigest()


def check_args(check: CheckToPass) -> JsonObject:
    """What the card of ``check`` carries beside its step."""
    return {CHECK_KEY: {"url": check.url, "challenge": check.challenge}}


def check_of(args: Mapping[str, JsonValue]) -> CheckToPass | None:
    """The check a card's ``args`` carry; ``None`` for any other card."""
    kept: JsonValue = args.get(CHECK_KEY)
    return None if kept is None else CheckToPass.model_validate(kept)


def check_summary(host: str) -> str:
    """The card's words, also where a page does not know this kind of card."""
    return (
        f"{host} asks whether you are human, and Dot could not pass it. Say yes when you are ready: the page opens in "
        "a plain Chrome window on the Mac, you pass the check there, and Dot goes on from it"
    )


def left_check_text(left: LeftCheck, host: str) -> str:
    """What the run is told of a check left to the owner: it goes on without that page."""
    go_on: str = (
        "Do not open this page again by yourself. Go on with the rest of the work, or get what it held from another "
        "source; if nothing is left to do without it, end the run and say what waits."
    )
    match left.how:
        case "left":
            return (
                f"The check on {host} waits for the user on a card ({left.approval_id}), and they were told. {go_on} "
                "When they are ready to pass it, you are told in this conversation."
            )
        case "waits":
            return f"The check on {host} waits for the user on a card already ({left.approval_id}). {go_on}"
        case "skipped":
            return f"The user skipped the check on {host} ({left.approval_id}), so nobody passes it. {go_on}"
        case "unkept":
            return f"The check on {host} could not be left to the user on a card. {go_on}"


def ready_text(approval_id: str, check: CheckToPass, note: str) -> str:
    """What the run is told when the owner is ready to pass ``check``: Dot's words, which vouch for nothing; only the
    ``note`` they wrote is theirs."""
    said: str = "" if note.strip() == "" else f" They wrote: {note.strip()}"
    return (
        f"The user is ready to pass the check on {check.host} now ({approval_id}). Call {HANDOFF_TOOL} with the url "
        f"{check.url} as your next step: it opens the page for them in a plain window and waits. Then go on with what "
        f"needed that page, and do not repeat what is already done.{said}"
    )
