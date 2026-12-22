"""The sources a schedule's firing looks at first, without a model, so that a routine runs only when its data changed
(item 2138).

A schedule may name up to :data:`MOST_SOURCES` sources: the address of a page, a feed or an API answer (``http`` or
``https``), ``mail`` (the newest Gmail Primary or Outlook Focused inbox messages of every mail account signed in) or
``github`` (the owner's unread GitHub notifications). Each firing reads each source once, with no model, and keeps a
fingerprint of it: the SHA-256 of a page's visible text (an HTML page without its scripts, styles and tags, its
blanks collapsed; any other answer whole), or of the ids of the messages or notifications listed.

What must hold, decided by :func:`decide` from the fingerprints and nothing else:

- A firing starts its run unless every source was read and looks as it did when the schedule's last run that a firing
  started ended done. Only then is it quiet: no run, no model call, the status says so.
- A source that could not be read (an answer other than 2xx, a timeout, a refused or missing account, a 429) wakes the
  run, never quiet: a missed alert costs more than a call.
- A source never read before (a new schedule, a source added) wakes the run.
- After ``every - 1`` quiet firings in a row the next one wakes the run whatever the fingerprints say (``[scheduler]
  watch_look_every``): the run can still find changes the fingerprint misses, including replies sorted into Gmail
  Promotions or Outlook Other.
- The fingerprints a firing read become the schedule's only when its run ends done (:func:`after_done`): a run that
  failed or was cancelled leaves the old ones, so the next firing sees the change again.

Nothing a source holds reaches a run: the run is told which sources changed or could not be read, by the addresses the
owner gave, so it starts no more tainted than a firing without sources.
"""

import asyncio
import hashlib
import html
import ipaddress
import re
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import Field, ValidationError

from dotagent.connectors import google, graph
from dotagent.connectors.http import AccountApi
from dotagent.connectors.types import MailList
from dotagent.core.errors import DotError, InvalidValueError, NotFoundError, StoreError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.oauth.accounts import Accounts
from dotagent.oauth.tokens import Account
from dotagent.proactive.github import GITHUB_TOKEN_NAME, Notifications, read_notifications
from dotagent.scheduler.records import read_record
from dotagent.secrets import optional_secret
from dotagent.store.db import Store

log = get_logger(__name__)

WATCH_MAIL: str = "mail"
WATCH_GITHUB: str = "github"
MOST_SOURCES: int = 5
SOURCE_CHARS: int = 500
# How long one read of a page may take, how much of its answer is read, and how many times it is tried.
PAGE_TIMEOUT_S: float = 15.0
PAGE_BYTES: int = 2_000_000
PAGE_ATTEMPTS: int = 2
MOST_REDIRECTS: int = 3
_RETRY_WAIT_S: float = 1.0
# The newest messages of an inbox a fingerprint is made of.
MAIL_LISTED: int = 10
# The quiet firings a schedule's state keeps the times of, for the usage's count of runs not started.
QUIET_KEPT_S: float = 31 * 86_400.0
_STATE_KEY: str = "scheduler.watch."
_USER_AGENT: str = "Dot-routine-check/1.0"
_DROPPED: re.Pattern[str] = re.compile(r"<(script|style|noscript|template)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_COMMENT: re.Pattern[str] = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG: re.Pattern[str] = re.compile(r"<[^>]*>")

type WakeWhy = Literal["first", "changed", "failed", "due"]


class Looked(FrozenModel):
    """What one look at a schedule's sources read: ``prints`` the fingerprint of each source read, ``failed`` why each
    other one could not be."""

    prints: dict[str, str]
    failed: dict[str, str]


class WatchState(FrozenModel):
    """What a schedule keeps between firings: ``prints`` the fingerprints as they were when its last firing's run ended
    done, ``pending`` those its newest woken firing read (kept once its run ends done), ``quiet_in_row`` the quiet
    firings since the last one that woke a run, ``quiet_at`` when the quiet firings of the last month were."""

    prints: dict[str, str] = Field(default_factory=dict)
    pending: dict[str, str] | None = None
    quiet_in_row: int = Field(default=0, ge=0)
    quiet_at: tuple[float, ...] = ()


NO_STATE: WatchState = WatchState()


class WatchWake(FrozenModel):
    """A look that woke a firing: the ``opening`` its run is told, and what was ``looked`` at, which is kept once the
    firing's claim stands."""

    opening: str
    looked: Looked


class WatchDecision(FrozenModel):
    """Whether a firing wakes a run, ``why`` (``None`` when it does not) and the ``sources`` the reason is about."""

    wake: bool
    why: WakeWhy | None
    sources: tuple[str, ...]


def watch_source(source: str) -> str:
    """``source`` as a watched source (``mail``, ``github`` or an ``http``/``https`` address with a host and no
    credentials), its blanks trimmed; an :class:`InvalidValueError` saying why it is not one."""
    said: str = source.strip()
    if said in (WATCH_MAIL, WATCH_GITHUB):
        return said
    parts = urlsplit(said)
    if (
        len(said) > SOURCE_CHARS
        or parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or any(character.isspace() for character in said)
    ):
        raise InvalidValueError(
            "a watched source is a page's http or https address (no user name or password in it), 'mail' or 'github'",
            {"source": said[:SOURCE_CHARS]},
        )
    return said


def watch_sources(sources: Sequence[str]) -> tuple[str, ...]:
    """``sources`` as a schedule keeps them: each one checked (:func:`watch_source`), the same one once, in the order
    given, at most :data:`MOST_SOURCES`."""
    kept: list[str] = []
    for source in sources:
        checked: str = watch_source(source)
        if checked not in kept:
            kept.append(checked)
    if len(kept) > MOST_SOURCES:
        raise InvalidValueError(
            f"a schedule watches at most {MOST_SOURCES} sources", {"sources": len(kept), "most": MOST_SOURCES}
        )
    return tuple(kept)


def page_text(body: str) -> str:
    """The visible text of an HTML page: without its scripts, styles and comments, its tags taken out, its entities read
    and its blanks collapsed to one space."""
    text: str = _TAG.sub(" ", _COMMENT.sub(" ", _DROPPED.sub(" ", body)))
    return " ".join(html.unescape(text).split())


def page_print(content_type: str, body: bytes) -> str:
    """The fingerprint of a page's answer: of its visible text when it is HTML, of the answer whole otherwise."""
    if "html" in content_type.casefold():
        return _digest(page_text(body.decode("utf-8", errors="replace")).encode("utf-8"))
    return _digest(body)


def items_print(keys: Sequence[str]) -> str:
    """The fingerprint of a list of items by their keys, whatever their order."""
    return _digest("\n".join(sorted(keys)).encode("utf-8"))


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def decide(state: WatchState, sources: Sequence[str], looked: Looked, every: int) -> WatchDecision:
    """Whether a firing of a schedule watching ``sources`` wakes its run, from what it read (``looked``) against the
    fingerprints of ``state``, after at most ``every - 1`` quiet firings in a row. The order of the reasons is the
    order of what it would cost to miss: a source not read, a source never read, a change, the regular look."""
    failed: tuple[str, ...] = tuple(source for source in sources if source not in looked.prints)
    if failed:
        return WatchDecision(wake=True, why="failed", sources=failed)
    first: tuple[str, ...] = tuple(source for source in sources if source not in state.prints)
    if first:
        return WatchDecision(wake=True, why="first", sources=first)
    changed: tuple[str, ...] = tuple(source for source in sources if looked.prints[source] != state.prints[source])
    if changed:
        return WatchDecision(wake=True, why="changed", sources=changed)
    if state.quiet_in_row + 1 >= every:
        return WatchDecision(wake=True, why="due", sources=())
    return WatchDecision(wake=False, why=None, sources=())


def after_quiet(state: WatchState, now: float) -> WatchState:
    """``state`` after a quiet firing at ``now``: one more in a row, its time kept with those of the last month."""
    kept: tuple[float, ...] = tuple(moment for moment in state.quiet_at if moment >= now - QUIET_KEPT_S)
    return state.model_copy(update={"quiet_in_row": state.quiet_in_row + 1, "quiet_at": (*kept, now)})


def after_wake(state: WatchState, sources: Sequence[str], looked: Looked) -> WatchState:
    """``state`` after a firing that woke its run: what it read is pending until the run ends done (a source it could
    not read keeps the fingerprint it had, so that it is no change once read again), and the row of quiet firings
    starts again."""
    pending: dict[str, str] = {}
    for source in sources:
        read: str | None = looked.prints.get(source, state.prints.get(source))
        if read is not None:
            pending[source] = read
    return state.model_copy(update={"pending": pending, "quiet_in_row": 0})


def after_done(state: WatchState) -> WatchState:
    """``state`` once the run of its newest woken firing ended done: what that firing read is the schedule's."""
    if state.pending is None:
        return state
    return state.model_copy(update={"prints": state.pending, "pending": None})


def quiet_since(state: WatchState, since: float) -> int:
    """How many firings of ``state``'s schedule were quiet since ``since``."""
    return sum(1 for moment in state.quiet_at if moment >= since)


def _quoted(sources: Sequence[str]) -> str:
    return ", ".join(sources)


def watch_opening(decision: WatchDecision, failures: Mapping[str, str]) -> str:
    """What the run of a firing that woke is told of why, by the sources' addresses alone (nothing they hold)."""
    if decision.why == "changed":
        return f"(Its watched sources changed since its last run: {_quoted(decision.sources)}.)"
    if decision.why == "failed":
        said: str = "; ".join(f"{source}: {failures.get(source, 'not read')}" for source in decision.sources)
        return f"(Its watched sources could not be read without a model, so it runs as usual: {said}.)"
    if decision.why == "first":
        return f"(Its watched sources are read for the first time: {_quoted(decision.sources)}.)"
    return "(Its watched sources look unchanged; this is its regular look all the same.)"


QUIET_STATUS: str = "quiet: nothing new on its watched sources"


# ----- reading the sources (the adapters at the edge) ---------------------------------------------------------------


class RedirectRefusedError(InvalidValueError):
    """A watched page redirected where it is not followed (another host, another port of a local one, past the most
    redirects): the same answer every time, so it is not tried again."""


def _local(host: str) -> bool:
    """Whether ``host`` names this Mac or a private network, where another port is another service."""
    if host == "localhost" or host.endswith(".local"):
        return True
    try:
        address: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


def same_place(start: httpx.URL, to: httpx.URL) -> bool:
    """Whether a redirect from ``start`` to ``to`` is followed: the same host, and for a local host the same port too
    (a public host may move from http to https, which changes the port)."""
    return to.host == start.host and (_port(to) == _port(start) or not _local(start.host))


def _port(url: httpx.URL) -> int:
    """The port ``url`` reaches, its scheme's own when it names none (httpx gives ``None`` for 80 and 443)."""
    return url.port or (443 if url.scheme == "https" else 80)


async def _read_once(client: httpx.AsyncClient, address: str) -> str:
    """The fingerprint of the page at ``address`` read once, following at most :data:`MOST_REDIRECTS` redirects that
    :func:`same_place` allows; a :class:`RedirectRefusedError` for one it does not, an :class:`InvalidValueError`
    saying what was answered otherwise."""
    start: httpx.URL = httpx.URL(address)
    request: httpx.Request = client.build_request("GET", address)
    for _ in range(MOST_REDIRECTS + 1):
        response: httpx.Response = await client.send(request, stream=True)
        try:
            if response.next_request is not None:
                if not same_place(start, response.next_request.url):
                    raise RedirectRefusedError(
                        "the page redirected to another host or local port, which is not followed",
                        {
                            "source": address,
                            "to": f"{response.next_request.url.host}:{_port(response.next_request.url)}",
                        },
                    )
                request = response.next_request
                continue
            if not response.is_success:
                raise InvalidValueError(f"the page answered HTTP {response.status_code}", {"source": address})
            body: bytearray = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > PAGE_BYTES:
                    break
            return page_print(response.headers.get("content-type", ""), bytes(body[:PAGE_BYTES]))
        finally:
            await response.aclose()
    raise RedirectRefusedError(f"the page redirected more than {MOST_REDIRECTS} times", {"source": address})


async def _read_page(client: httpx.AsyncClient, address: str) -> str:
    """The fingerprint of the page at ``address`` (:func:`_read_once`), tried at most :data:`PAGE_ATTEMPTS` times with a
    growing wait, each failure logged; the last failure raised as an :class:`InvalidValueError`."""
    last: str = ""
    for attempt in range(1, PAGE_ATTEMPTS + 1):
        try:
            return await _read_once(client, address)
        except RedirectRefusedError as error:
            log.warning("watch_page_not_read", source=address, attempt=attempt, error=error.message)
            raise
        except InvalidValueError as error:
            last = error.message.removeprefix("the page ")
        except httpx.HTTPError as error:
            last = f"could not be reached ({type(error).__name__})"
        log.warning("watch_page_not_read", source=address, attempt=attempt, error=last)
        if attempt < PAGE_ATTEMPTS:
            await asyncio.sleep(_RETRY_WAIT_S * attempt)
    raise InvalidValueError(f"the page {last}", {"source": address})


async def _inbox(accounts: Accounts, account: Account) -> MailList:
    api: AccountApi = AccountApi(accounts, account.provider, account.address)
    if account.provider == "google":
        return await google.search_gmail(api, "in:inbox category:primary", MAIL_LISTED)
    return await graph.focused_inbox(api, MAIL_LISTED)


async def _read_mail(accounts: Accounts) -> str:
    """The fingerprint of the newest Primary or Focused inbox messages of every signed-in mail account.

    Raise :class:`InvalidValueError` when no account is signed in."""
    signed_in: list[Account] = await accounts.accounts()
    if not signed_in:
        raise InvalidValueError("no mail account is signed in (Settings › Connect apps)", {"source": WATCH_MAIL})
    keys: list[str] = []
    for account in signed_in:
        found: MailList = await _inbox(accounts, account)
        keys.extend(f"{account.address}:{message.id}" for message in found.messages)
    return items_print(keys)


async def _read_github(accounts: Accounts) -> str:
    """The fingerprint of the owner's unread GitHub notifications; an :class:`InvalidValueError` without a token."""
    token: str | None = await asyncio.to_thread(optional_secret, GITHUB_TOKEN_NAME)
    if token is None:
        raise InvalidValueError("GitHub is not set up (Settings › Connect apps)", {"source": WATCH_GITHUB})
    answer: Notifications = await read_notifications(accounts, token, None)
    return items_print([f"{item.id}@{item.updated_at.isoformat()}" for item in answer.notifications])


async def _read_one(client: httpx.AsyncClient, accounts: Accounts, source: str) -> tuple[str, str | None, str]:
    """``(source, fingerprint, "")`` once read, ``(source, None, why)`` when it could not be."""
    try:
        if source == WATCH_MAIL:
            return source, await _read_mail(accounts), ""
        if source == WATCH_GITHUB:
            return source, await _read_github(accounts), ""
        return source, await _read_page(client, source), ""
    except DotError as error:
        log.warning("watch_source_not_read", source=source, error=error.message, context=error.context)
        return source, None, error.message


async def look_sources(
    sources: Sequence[str], accounts: Accounts, transport: httpx.AsyncBaseTransport | None
) -> Looked:
    """Read every source of ``sources`` at once, with no model: what each came to. ``transport`` is ``None`` but in
    tests."""
    began: float = time.monotonic()
    async with httpx.AsyncClient(
        timeout=PAGE_TIMEOUT_S,
        follow_redirects=False,
        headers={"User-Agent": _USER_AGENT},
        transport=transport,
    ) as client:
        read: list[tuple[str, str | None, str]] = await asyncio.gather(
            *(_read_one(client, accounts, source) for source in sources)
        )
    prints: dict[str, str] = {source: found for source, found, _ in read if found is not None}
    failed: dict[str, str] = {source: why for source, found, why in read if found is None}
    log.info("watch_looked", sources=len(sources), failed=len(failed), took_s=round(time.monotonic() - began, 2))
    return Looked(prints=prints, failed=failed)


# ----- the state in the store --------------------------------------------------------------------------------------


def _key(schedule_id: str) -> str:
    return f"{_STATE_KEY}{schedule_id}"


def _parse(raw: str) -> WatchState:
    """The state kept as ``raw``; a :class:`StoreError` for one that cannot be read."""
    try:
        return WatchState.model_validate_json(raw)
    except ValidationError as exc:
        # Without the cause and its text, which quote what was stored: the addresses the owner watches.
        raise StoreError("a schedule's watch state cannot be read", {"errors": exc.error_count()}) from None


def _changed(raw: str | None, change: Callable[[WatchState], WatchState]) -> str:
    return dumps_compact(change(NO_STATE if raw is None else _parse(raw)).model_dump(mode="json"))


async def read_state(store: Store, schedule_id: str) -> WatchState:
    """What the schedule ``schedule_id`` keeps between firings; nothing for one that never looked. A state that cannot
    be read is moved aside (:func:`read_record`), so that the next firing is a first look."""
    return await read_record(store, _key(schedule_id), _parse, NO_STATE)


async def _sources_of(store: Store, schedule_id: str) -> tuple[str, ...] | None:
    """What the schedule watches now; ``None`` when it was deleted."""
    try:
        return (await store.get_schedule(schedule_id)).options.watch
    except NotFoundError:
        return None


async def keep_look(
    store: Store, schedule_id: str, sources: tuple[str, ...], change: Callable[[WatchState], WatchState]
) -> None:
    """Write what a firing's look at ``sources`` makes of the state as it is now (``change``), not as it was before the
    look. Nothing is written for a schedule that was deleted or watches other sources since."""
    if await _sources_of(store, schedule_id) != sources:
        log.info("schedule_watch_look_dropped", schedule_id=schedule_id)
        return
    await read_state(store, schedule_id)
    await store.kv_update(_key(schedule_id), lambda raw: _changed(raw, change))
    # A delete that came between the check and the write forgot the state before it was written.
    if await _sources_of(store, schedule_id) is None:
        await forget_state(store, schedule_id)


async def keep_done(store: Store, schedule_id: str) -> None:
    """Make what the schedule's newest woken firing read its own, its run having ended done (:func:`after_done`)."""

    if await store.kv_get(_key(schedule_id)) is None:
        return
    await read_state(store, schedule_id)
    await store.kv_update(_key(schedule_id), lambda raw: _changed(raw, after_done))


async def forget_state(store: Store, schedule_id: str) -> None:
    await store.kv_delete(_key(schedule_id))
    await store.kv_delete(f"{_key(schedule_id)}.unreadable")
