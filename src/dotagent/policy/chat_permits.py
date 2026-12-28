"""The owner's "don't ask again in this chat" (item 866): a yes on a card, its box ticked, holds for the step's kind in
that chat. The kind is the tool, its flags, and where it reaches; some steps are never remembered. Pure functions, read
by the gate (which answers a step from a chat's permit) and by the route that takes the owner's yes.

Its wider sibling is a site the owner gave Dot a free hand on (item 4371): every step on its pages, in every chat. It is
kept beside the chats' permits, as one of the chat :data:`EVERY_CHAT`."""

import re
from collections.abc import Collection
from urllib.parse import urlsplit

from dotagent.core.types import JsonObject
from dotagent.policy.spend import find_amounts
from dotagent.policy.types import ActionInfo, Flag

# What a yes never covers past the step it was given for: money, a credential or a password manager's fill,
# Dot's own files. Each such step waits for the owner every time.
NEVER_REMEMBERED: frozenset[Flag] = frozenset({"financial", "credential", "vault_fill", "self_change"})
# The severities of a card that holds no permit: a hand-off is the owner's to do, a question the run asked is answered
# by its words, a secret's card by its value (item 857).
NOT_REMEMBERED_SEVERITIES: frozenset[str] = frozenset({"handoff", "question", "secret"})
# The decision sources whose question is the owner's each time: a step of a chat of Dot's own initiative (item 850), and
# the one about Dot's own files. The one a run's reading of outside content raised is remembered, as any other: the
# owner's word of 2026-10-31, asked whether a yes should hold in a run that read a page, a mail or a tool's answer
# ("okumuş olsa da sorma"), knowing what that content could plant within the kind. So is the one of a run started by
# voice (item 4368, the owner's word of 2026-12-28), but only by a yes given on such a run's own card
# (:func:`voice_kind`).
NOT_REMEMBERED_SOURCES: frozenset[str] = frozenset({"initiative", "own_files"})
# What a yes on the card of a run started by voice never covers past its step (item 4368): a misheard sentence must not
# delete, and "Delete" on a page is one kind, whatever it deletes.
NOT_REMEMBERED_BY_VOICE: frozenset[Flag] = frozenset({"destructive"})
# The mark of a voice task's question in its card's record.
SPOKEN_CARD: str = "spoken"
# Who answered a step from a chat's permit.
CHAT_PERMIT_DECIDER: str = "chat-permit"
_SHELL_KINDS: frozenset[str] = frozenset({"shell"})
# The tool whose command's record names its folder (``Run: … in <folder>``), the one shell step that may be remembered.
_COMMAND_TOOLS: frozenset[str] = frozenset({"shell"})
_RUN_PREFIX: str = "Run: "
# The "chat" of a permit that holds in every chat: no chat has this id, so deleting one takes none of these.
EVERY_CHAT: str = ""
# Where a card's record keeps the site a yes may open (:func:`site_of_step`), as the gate read it when it asked.
CARD_SITE: str = "site"
# A public name: labels with a dot between, the last of letters. An address of numbers, ``localhost`` and a name of one
# label are the Mac's own or the network's, where the same name is another machine elsewhere.
_PUBLIC_NAME: re.Pattern[str] = re.compile(r"(?:[a-z0-9_-]+\.)+[a-z][a-z0-9-]*[a-z0-9]")
# What a control that hands money over is called where the words that pay do not say so.
_MONEY_WORDS: re.Pattern[str] = re.compile(
    r"\b(?:tips?|gifts?|donat\w*|money|cash|coins?|credits?|bahşiş\w*|hediye\w*|bağış\w*|para(?:yı|nı|sı|sını|m|mı|lar\w*)?)\b",
    re.IGNORECASE,
)
_SITE_KIND: str = "site|"


def _site(target: str) -> str | None:
    """The host a page's address reaches; ``None`` for no web address, one whose host cannot be read, and one whose
    host is not ASCII: the ASCII form a request sends such a name in is not the one Python's codec gives (``ß``), so
    such a step holds for its exact address alone (the independent review of item 866)."""
    try:
        parts = urlsplit(target)
        host: str | None = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or not host.isascii():
        return None
    return host.lower()


def _reach(tool: str, kind: str, target: str, summary: str) -> str:
    """Where a step reaches: a page's site, or else the step itself. A step that reaches a shell (a command, an
    AppleScript, lines typed into a terminal) is its exact text with its summary, which names the folder it runs in:
    what a command line does is not told by its program (a script the run can rewrite, an interpreter, a program that
    runs another from its arguments), so the same line in the same folder is the kind, and no other (the pre-push
    review of item 866). Any other step reaches its target (an MCP server, an application)."""
    if kind in _SHELL_KINDS:
        return f"line:{target.strip()}|{summary.strip()}"
    site: str | None = _site(target)
    if site is not None:
        return f"site:{site}"
    return f"target:{target.strip().lower()}"


def permit_key(tool: str, kind: str, flags: Collection[str], target: str, summary: str) -> str:
    """The kind of a step, as a chat's permit holds it: its tool, its flags in order, and where it reaches."""
    return f"{tool}|{','.join(sorted(set(flags)))}|{_reach(tool, kind, target, summary)}"


def key_of_action(info: ActionInfo) -> str:
    return permit_key(info.tool, info.kind, info.flags, info.target, info.summary)


def voice_kind(kind: str) -> str:
    """The kind ``kind`` as a run started by voice holds it (item 4368): a yes given on a typed task's card answers no
    step of such a run, whose words may be the room's and not the owner's."""
    return f"voice|{kind}"


def spoken_card(args: JsonObject) -> bool:
    """Whether the card of this record asked a voice task's question (item 4368), as the gate wrote it on the card when
    it asked: a typed task that hears a spoken request while its card stands makes no voice card of it."""
    return args.get(SPOKEN_CARD) is True


def web_site(address: str) -> str | None:
    """The site of a page's ``https`` address: its host without ``www.``; ``None`` for one on another scheme or port,
    and for no public name (item 4371). A part of a site (``mail.example.com``) is a site of its own."""
    try:
        parts = urlsplit(address)
        port: int | None = parts.port
    except ValueError:
        return None
    host: str | None = _site(address)
    if host is None or parts.scheme != "https" or port not in (None, 443) or _PUBLIC_NAME.fullmatch(host) is None:
        return None
    return host.removeprefix("www.")


def names_money(label: str) -> bool:
    """Whether a control called ``label`` may hand money over though no paying word says so ("Send €500", "Send
    gift")."""
    return bool(find_amounts(label)) or _MONEY_WORDS.search(label) is not None


def site_of_step(info: ActionInfo) -> str | None:
    """The site a step on a page is on (item 4371); ``None`` for a step whose tool does not say that all it acts on
    stands there (:attr:`ActionInfo.on_site`): a script, a command, an element in another site's frame."""
    return web_site(info.target) if info.on_site else None


def site_kind(site: str) -> str:
    """How a permit names the ``site`` Dot has a free hand on."""
    return f"{_SITE_KIND}{site}"


def site_of_kind(kind: str) -> str | None:
    """The site of a permit's ``kind``; ``None`` for the kind of a step."""
    return kind.removeprefix(_SITE_KIND) if kind.startswith(_SITE_KIND) else None


def reached_site(kind: str) -> str | None:
    """The host the steps of a permit's ``kind`` reach (:func:`permit_key`, a voice task's too); ``None`` for steps that
    reach no page."""
    reach: str = kind.removeprefix("voice|").split("|", 2)[-1]
    return reach.removeprefix("site:") if reach.startswith("site:") else None


def may_open_site(flags: Collection[str], severity: str, source: str | None) -> bool:
    """Whether a site the owner gave Dot a free hand on answers a step of these ``flags`` (item 4371): every question,
    a deletion's and one of a run started by voice among them, but money's, a credential's, a password manager's fill's,
    one about Dot's own files, a hand-off, a question of the run's, a secret's card and one of Dot's own initiative."""
    return (
        severity not in NOT_REMEMBERED_SEVERITIES
        and (source is None or source not in NOT_REMEMBERED_SOURCES)
        and not NEVER_REMEMBERED.intersection(flags)
    )


def key_of_record(args: JsonObject, tool: str) -> str | None:
    """The kind of the step an approval's card asked about, from its record (``_describe``); ``None`` for a record
    that does not say it."""
    kind: object = args.get("kind")
    flags: object = args.get("flags")
    target: object = args.get("target")
    summary: object = args.get("summary")
    if not (isinstance(kind, str) and isinstance(target, str) and isinstance(summary, str)):
        return None
    if not (isinstance(flags, list) and all(isinstance(flag, str) for flag in flags)):
        return None
    return permit_key(tool, kind, [str(flag) for flag in flags], target, summary)


def may_remember(flags: Collection[str], severity: str, source: str | None, tool: str = "", kind: str = "") -> bool:
    """Whether a yes to a step of these ``flags``, asked on a card of ``severity`` for a decision of ``source``, may
    hold for its kind in its chat. A step that reaches a shell other than the shell tool's own (lines typed into a
    terminal session or into Terminal from the desktop, an AppleScript) never does: its record does not name the folder
    it runs in, so the same line elsewhere would be its kind (the pre-push review of item 866)."""
    return (
        severity not in NOT_REMEMBERED_SEVERITIES
        and (source is None or source not in NOT_REMEMBERED_SOURCES)
        and not NEVER_REMEMBERED.intersection(flags)
        and not (source == "voice" and NOT_REMEMBERED_BY_VOICE.intersection(flags))
        and (kind not in _SHELL_KINDS or tool in _COMMAND_TOOLS)
    )
