"""A sign-in the owner types on a run's secret card (item 4378): ``ask_secret`` with ``sign_in`` asks for the account
and password of the website the run's tab is on. The website is taken from that page's address as the card is asked, and
the card's words are Dot's and name it. The values are held for the chat (:mod:`dotagent.agent.held_secrets`) and typed
by ``browser_fill_login`` alone, on pages of exactly that scheme, host and port."""

from collections.abc import Sequence, Set
from urllib.parse import urlsplit

from dotagent.agent.held_secrets import MOST_USERNAME_CHARS, HeldSignIn
from dotagent.core.text import HELD_SECRET_MIN_CHARS
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.vault.hosts import SameOrigin, fills_on, website_problem
from dotagent.vault.items import MOST_PASSWORD_CHARS

# The tool that opens a secret card (``tools.meta``).
ASK_SECRET_TOOL: str = "ask_secret"
# The tool that types a login, a card's sign-in among them (``tools.browser``).
FILL_LOGIN_TOOL: str = "browser_fill_login"
# The names of the card's fields, under which its client sends the answers.
USERNAME_FIELD: str = "USERNAME"
PASSWORD_FIELD: str = "PASSWORD"
# The port of an address that names none, by its scheme.
_OWN_PORTS: dict[str, int] = {"https": 443, "http": 80}


class SignInCard(FrozenModel):
    """What a sign-in card asks for: the website, and the account's name, empty when the card asks for it too."""

    website: str
    username: str


def opens_sign_ins(browser_mode: str) -> bool:
    """Whether a website's login may be asked for on a card: not in the user's own Chrome (``[browser] mode`` is
    ``attach``), where Dot types no password. Pure."""
    return browser_mode != "attach"


def card_website(url: str) -> str | None:
    """The website a sign-in card asked on the page ``url`` is for: the page's own scheme, host and port, with no user
    name and nothing of the host left out; ``None`` for a page a login is never filled on (:func:`fills_on`). Pure."""
    origin: SameOrigin | None = SameOrigin.of(url)
    if origin is None:
        return None
    host: str = f"[{origin.host}]" if ":" in origin.host else origin.host
    port: str = "" if origin.port == _OWN_PORTS[origin.scheme] else f":{origin.port}"
    website: str = f"{origin.scheme}://{host}{port}"
    return website if fills_on(url, (website,)) else None


def card_fills_on(url: str, website: str) -> bool:
    """Whether a sign-in typed on a card for ``website`` may be typed on the page at ``url``: a page a saved login of
    the website fills on, and of exactly its scheme, host and port, no host under it and no sign-in host beside it.
    Pure."""
    origin: SameOrigin | None = SameOrigin.of(website)
    return origin is not None and fills_on(url, (website,)) and origin(url)


def site_of(website: str) -> str:
    """How a card's website is named to the owner: its host as it is, ``www.`` too, and its port when it has one of its
    own. Pure."""
    return urlsplit(website).netloc


def sign_in_card(args: JsonObject) -> SignInCard | None:
    """The sign-in a card (an approval's ``args``) asks for, or ``None`` for a card of secrets. Pure."""
    asked: object = args.get("sign_in")
    return None if asked is None else SignInCard.model_validate(asked)


def still_held(held: Sequence[HeldSignIn], saved: Set[str]) -> list[HeldSignIn]:
    """The sign-ins of ``held`` that may still be filled: one kept as a login of the vault (``saved``, their ids) ends
    as that login is removed. Pure."""
    return [one for one in held if one.item_id is None or one.item_id in saved]


def card_title(card: SignInCard) -> str:
    """The card's title, Dot's own words, which name the site before anything a run wrote. Pure."""
    account: str = f" as {card.username}" if card.username else ""
    return f"Sign in to {site_of(card.website)}{account}"


def card_details(card: SignInCard, why: str, replaces: bool) -> JsonObject:
    """The card as its clients draw it: the username's field when the run does not know the account, and the password's.
    ``replaces`` marks the password as one that keeping may put in place of a saved one. A website the vault keeps no
    login for (a host with no dot) offers no keeping. Pure."""
    host: str = site_of(card.website)
    password: JsonObject = {
        "name": PASSWORD_FIELD,
        "label": f"Password for {host}",
        "kind": "secret",
        "min_chars": HELD_SECRET_MIN_CHARS,
        "max_chars": MOST_PASSWORD_CHARS,
    }
    if replaces:
        password["saved"] = True
    username: JsonObject = {
        "name": USERNAME_FIELD,
        "label": f"Username for {host}",
        "kind": "text",
        "min_chars": 1,
        "max_chars": MOST_USERNAME_CHARS,
    }
    keeps: bool = website_problem(card.website) is None
    kept: str = " If you keep it, it is filled like your other saved passwords." if keeps else ""
    line: str = (
        f"Dot types this into {host} only and never shows the password to the model. A command of a yolo or free run "
        f"could read the file it is held in for 24 hours.{kept}"
    )
    details: JsonObject = {
        "label": card_title(card),
        "why": f"{line}\n\n{why}",
        # Dot's own words apart, for a phone that says them in the owner's language.
        "dots_line": line,
        "fields": [password] if card.username else [username, password],
        "sign_in": {"website": card.website, "username": card.username},
    }
    if keeps:
        details["keep_max_chars"] = MOST_PASSWORD_CHARS
    # A card of one field keeps its name where an older client reads it, as a card of one secret does.
    if card.username:
        details["name"] = PASSWORD_FIELD
    return details
