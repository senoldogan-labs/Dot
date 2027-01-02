"""The watchers of the owner (item 571): what each is (a kind, the owner's words, how often it looks, what it does) and
what it keeps between looks (its cursor, what it has handled, when it told), held in the store's key/value table as one
JSON book so that a restart neither repeats nor misses.

The owner changes a watcher's choices (:func:`change_watcher`) and the loop changes its state
(:func:`update_state`), each by an atomic read and write of the whole book, so neither undoes the other's change."""

import hashlib
from collections.abc import Callable
from typing import Literal

from pydantic import Field, StrictBool, ValidationError

from dotagent.core.errors import InvalidValueError, NotFoundError, RunConflict, StoreError
from dotagent.core.ids import new_id
from dotagent.core.types import FrozenModel
from dotagent.llm.types import Effort, Speed
from dotagent.policy.types import ApprovalMode
from dotagent.scheduler.precheck import ready_check
from dotagent.store.db import Store
from dotagent.store.models import RunMade

# The key of the kv table that holds the book of watchers, a :class:`Book` as JSON.
WATCHERS_KEY: str = "proactive.watchers"
# The key that holds the id of the chat the tells are kept in (``Watchers``), a thread's id.
WATCHERS_CHAT_KEY: str = "proactive.watchers.chat"
WATCHERS_CHAT_TITLE: str = "Watchers"
MOST_WATCHERS: int = 20
NAME_CHARS: int = 80
WORDS_CHARS: int = 1000
GOAL_CHARS: int = 4000
ADDRESS_CHARS: int = 320
MOST_MINUTES: int = 1440
CHECK_CHARS: int = 80
# How long a watcher a run set waits for its one wake before it gives up (item 4491).
WAKE_S: float = 14 * 86_400.0
# What a watcher keeps of what it handled: the keys of the newest items, so that one seen is not told twice. A mailbox
# gets far fewer in the days a look can still reach (:data:`dotagent.proactive.looks.MAX_AGE_S`).
SEEN_KEPT: int = 400
# The minutes a watcher is given when its kind says nothing else: mail and GitHub are looked at every five minutes, and
# the calendar tells an event a quarter of an hour before it starts.
DEFAULT_MINUTES: dict[str, int] = {"mail": 5, "github": 5, "calendar": 15, "check": 15}

# ``check`` (item 1855): the owner's check, an executable file in Dot's checks folder run without a model, is the look;
# what it printed when it said to wake is the one item.
type WatcherKind = Literal["mail", "calendar", "github", "check"]
type WatcherAction = Literal["tell", "run"]


class WatcherState(FrozenModel):
    """What a watcher keeps between its looks. ``primed`` is whether its first look is made: that one only sets the
    cursor and tells nothing. ``since`` is when its last look began (mail asks for what came after, a little before it,
    with ``seen`` taking out what it handled), ``modified`` the ``Last-Modified`` GitHub's last answer carried (the next
    request is a conditional one). ``seen`` are the keys of what it handled, the oldest first; ``told`` and ``ran`` the
    times of its tells and of the runs it started within the last hour, which its limits count. ``last`` says in words
    what its last look came to, and ``error`` why the last one failed (None when it did not); ``told_error`` is whether
    the owner was told of the failure that stands, so a cut look neither hides a real failure nor its recovery and a
    tell that could not go out is tried again (item 3130)."""

    primed: bool = False
    since: float | None = None
    modified: str | None = None
    seen: tuple[str, ...] = ()
    told: tuple[float, ...] = ()
    ran: tuple[float, ...] = ()
    looked_at: float | None = None
    next_look_at: float = 0.0
    error: str | None = None
    error_at: float | None = None
    told_error: bool = False
    last: str = ""


class WatcherWake(FrozenModel):
    """What a watcher a run set carries (item 4491): it wakes one chat once and is gone. ``thread_id`` is that chat, and
    the run there starts as the chat's next follow-up would have when the watcher was set (``mode``, ``model``,
    ``effort``, ``speed``, ``approvals``, ``goal_mode``, ``agent_id``). The watcher's name, words and goal are that
    run's wording: ``made_by_run`` holds the owner's words it held, which the woken run takes as theirs (as a schedule a
    run made does, item 2611), and is ``None`` once the owner writes the goal anew. ``from_outside`` says it had read
    content third parties can author, so what lists the watcher marks its reader. ``until`` is when it gives up."""

    thread_id: str
    until: float
    mode: Literal["task", "research"]
    model: str | None
    effort: Effort | None
    speed: Speed | None
    approvals: ApprovalMode | None
    goal_mode: bool | None
    agent_id: str | None
    made_by_run: RunMade | None
    from_outside: bool


class WatcherRecord(FrozenModel):
    """A watcher. ``account`` is the address of the Google or Microsoft account it looks in (mail and calendar; empty
    for GitHub, whose token Dot keeps with the connector). ``words`` are what the owner wants to hear of, in their own;
    ``minutes`` how often a mail or GitHub watcher looks, and how long before an event a calendar watcher tells.
    ``goal`` is what its run does for the owner when ``action`` is ``run`` (empty for ``tell``). ``check`` is the file
    name of the check a ``check`` watcher runs (item 1855), empty for the other kinds. ``wake`` is set for one a run
    set, which wakes its chat once (item 4491); ``None`` for the owner's."""

    id: str
    name: str
    kind: WatcherKind
    enabled: bool
    account: str
    words: str
    minutes: int
    action: WatcherAction
    goal: str
    created_at: float
    state: WatcherState
    check: str = ""
    # Left out of the book when there is none, so that a watcher of the owner's is kept as it was before waits.
    wake: WatcherWake | None = Field(default=None, exclude_if=lambda value: value is None)


class WatcherRequest(FrozenModel):
    """The choices of a watcher as the owner sets them: the whole of them, for a new watcher and for a change."""

    name: str = Field(min_length=1, max_length=NAME_CHARS)
    kind: WatcherKind
    enabled: bool = True
    account: str = Field(default="", max_length=ADDRESS_CHARS)
    words: str = Field(default="", max_length=WORDS_CHARS)
    minutes: int = Field(ge=1, le=MOST_MINUTES)
    action: WatcherAction = "tell"
    goal: str = Field(default="", max_length=GOAL_CHARS)
    check: str = Field(default="", max_length=CHECK_CHARS)


class WatcherSwitch(FrozenModel):
    enabled: StrictBool


class WatcherEdit(FrozenModel):
    revision: str = Field(strict=True, min_length=1, max_length=64)
    choices: WatcherRequest


# The whole of the choices with no revision is what a phone from before item 4195 sends: taken as it was then.
type WatcherPatch = WatcherSwitch | WatcherEdit | WatcherRequest


class WatcherView(FrozenModel):
    """A watcher as the page shows it: its choices and how its looks go, without the keys of what it handled.
    ``told`` is how many tells it made within the last hour, which its limit counts."""

    id: str
    revision: str
    name: str
    kind: WatcherKind
    enabled: bool
    account: str
    words: str
    minutes: int
    action: WatcherAction
    goal: str
    check: str
    created_at: float
    primed: bool
    looked_at: float | None
    next_look_at: float | None
    error: str | None
    error_at: float | None
    last: str
    told: int


class Book(FrozenModel):
    """Every watcher, in the order they were made."""

    items: tuple[WatcherRecord, ...] = ()


def watcher_revision(record: WatcherRecord) -> str:
    """A digest of just the owner's choices. Looks and state-only updates do not change it."""
    choices = record.model_dump_json(include=set(WatcherRequest.model_fields))
    return hashlib.sha256(choices.encode()).hexdigest()


def watcher_view(record: WatcherRecord, now: float) -> WatcherView:
    """``record`` as the page shows it at ``now``."""
    state: WatcherState = record.state
    return WatcherView(
        id=record.id,
        revision=watcher_revision(record),
        name=record.name,
        kind=record.kind,
        enabled=record.enabled,
        account=record.account,
        words=record.words,
        minutes=record.minutes,
        action=record.action,
        goal=record.goal,
        check=record.check,
        created_at=record.created_at,
        primed=state.primed,
        looked_at=state.looked_at,
        next_look_at=state.next_look_at if record.enabled else None,
        error=state.error,
        error_at=state.error_at,
        last=state.last,
        told=sum(1 for moment in state.told if now - moment < 3600.0),
    )


def checked(request: WatcherRequest) -> WatcherRequest:
    """``request`` with its words trimmed, or an :class:`InvalidValueError` that says what is missing for its kind: mail
    needs an account and words, the calendar an account, GitHub neither an account nor anything but a token Dot keeps,
    a check the file name of a check in Dot's checks folder and no account (item 1855); a watcher that starts a run
    needs the goal of that run, and one that only tells keeps none."""
    name: str = request.name.strip()
    account: str = request.account.strip()
    check: str = request.check.strip()
    words: str = request.words.strip()
    goal: str = request.goal.strip()
    if name == "":
        raise InvalidValueError("a watcher needs a name", {})
    if request.kind in ("mail", "calendar") and account == "":
        raise InvalidValueError("a mail or calendar watcher needs the account it looks in", {"kind": request.kind})
    if request.kind == "github" and account != "":
        raise InvalidValueError("a GitHub watcher looks at your own notifications: it takes no account", {})
    if request.kind == "check":
        if account != "":
            raise InvalidValueError("a check watcher runs your check: it takes no account", {})
        ready_check(check)
    elif check != "":
        raise InvalidValueError("only a check watcher runs a check", {"kind": request.kind})
    if request.kind == "mail" and words == "":
        raise InvalidValueError("a mail watcher needs your words: what you want to hear of", {})
    if request.action == "run" and goal == "":
        raise InvalidValueError("a watcher that starts a run needs the goal of the run", {})
    return request.model_copy(
        update={
            "name": name,
            "account": account,
            "words": words,
            "goal": goal if request.action == "run" else "",
            "check": check,
        }
    )


def _read(kept: str | None) -> Book:
    if kept is None:
        return Book()
    try:
        return Book.model_validate_json(kept)
    except ValidationError as error:
        raise StoreError("the watchers could not be read", {"errors": error.error_count()}) from error


async def list_watchers(store: Store) -> tuple[WatcherRecord, ...]:
    """Every watcher, in the order they were made."""
    return _read(await store.kv_get(WATCHERS_KEY)).items


async def get_watcher(store: Store, watcher_id: str) -> WatcherRecord:
    found: WatcherRecord | None = next((item for item in await list_watchers(store) if item.id == watcher_id), None)
    if found is None:
        raise NotFoundError("watcher not found", {"watcher_id": watcher_id})
    return found


async def _change_book(store: Store, change: Callable[[Book], Book]) -> Book:
    """The book after ``change`` made of it, read and written in one write that no other interleaves."""
    return _read(await store.kv_update(WATCHERS_KEY, lambda kept: change(_read(kept)).model_dump_json()))


async def add_watcher(
    store: Store, request: WatcherRequest, now: float, wake: WatcherWake | None = None
) -> WatcherRecord:
    """A new watcher, which looks for the first time at its next tick (that look tells nothing); ``wake`` for one a run
    set. Refused past :data:`MOST_WATCHERS`."""
    wanted: WatcherRequest = checked(request)
    made: WatcherRecord = WatcherRecord(
        id=new_id("wch"),
        name=wanted.name,
        kind=wanted.kind,
        enabled=wanted.enabled,
        account=wanted.account,
        words=wanted.words,
        minutes=wanted.minutes,
        action=wanted.action,
        goal=wanted.goal,
        created_at=now,
        # A check's first look is a real one: there is nothing already there to take as handled. So is a wait's (item
        # 4491), which counts only what comes after it is set, and that may come before the first look.
        state=WatcherState(primed=wanted.kind == "check" or wake is not None, since=None if wake is None else now),
        check=wanted.check,
        wake=wake,
    )

    def add(book: Book) -> Book:
        if len(book.items) >= MOST_WATCHERS:
            raise InvalidValueError(
                f"at most {MOST_WATCHERS} watchers: delete one first", {"watchers": len(book.items)}
            )
        return Book(items=(*book.items, made))

    await _change_book(store, add)
    return made


def _patched(item: WatcherRecord, request: WatcherPatch) -> WatcherRecord:
    if isinstance(request, WatcherSwitch):
        # A missing check must never prevent the owner from switching it off.
        if request.enabled and item.kind == "check":
            ready_check(item.check)
        state = (
            item.state.model_copy(update={"next_look_at": 0.0}) if request.enabled and not item.enabled else item.state
        )
        return item.model_copy(update={"enabled": request.enabled, "state": state})
    if isinstance(request, WatcherEdit) and request.revision != watcher_revision(item):
        raise RunConflict(
            "this watcher changed; refresh the list and reopen the form",
            {"watcher_id": item.id, "reason": "watcher_changed"},
        )
    wanted = checked(request.choices if isinstance(request, WatcherEdit) else request)
    elsewhere = (
        item.kind != wanted.kind or item.account.casefold() != wanted.account.casefold() or item.check != wanted.check
    )
    state = item.state
    if elsewhere:
        state = WatcherState(primed=wanted.kind == "check")
    elif wanted.enabled and not item.enabled:
        state = state.model_copy(update={"next_look_at": 0.0})
    # One the owner turns to telling only is theirs from then on, a watcher like any other. A goal they wrote anew is
    # theirs; one a form sends back as it was keeps who wrote it, as a schedule's does.
    wake: WatcherWake | None = item.wake if wanted.action == "run" else None
    if wake is not None and wanted.goal != item.goal:
        wake = wake.model_copy(update={"made_by_run": None})
    return item.model_copy(update={**wanted.model_dump(), "state": state, "wake": wake})


async def change_watcher(store: Store, watcher_id: str, request: WatcherPatch) -> WatcherRecord:
    """Set just the switch, or compare the opened form's choices before replacing them, in the same SQLite write."""

    def change(book: Book) -> Book:
        for index, item in enumerate(book.items):
            if item.id == watcher_id:
                updated = _patched(item, request)
                return Book(items=(*book.items[:index], updated, *book.items[index + 1 :]))
        raise NotFoundError("watcher not found", {"watcher_id": watcher_id})

    written = await _change_book(store, change)
    return next(item for item in written.items if item.id == watcher_id)


async def remove_watcher(store: Store, watcher_id: str) -> WatcherRecord:
    """Delete a watcher; returns what was deleted."""
    gone: list[WatcherRecord] = []

    def remove(book: Book) -> Book:
        gone.extend(item for item in book.items if item.id == watcher_id)
        if not gone:
            raise NotFoundError("watcher not found", {"watcher_id": watcher_id})
        return Book(items=tuple(item for item in book.items if item.id != watcher_id))

    await _change_book(store, remove)
    return gone[0]


async def update_state(
    store: Store, watcher_id: str, change: Callable[[WatcherState], WatcherState]
) -> WatcherRecord | None:
    """The watcher after ``change`` was made of its state, or ``None`` when it was deleted meanwhile (a look that ends
    after its watcher was deleted writes nothing). Only the state is written: a choice the owner changed while the look
    went on stays."""
    updated: list[WatcherRecord] = []

    def write(book: Book) -> Book:
        items: list[WatcherRecord] = []
        for item in book.items:
            if item.id != watcher_id:
                items.append(item)
                continue
            after: WatcherRecord = item.model_copy(update={"state": change(item.state)})
            updated.append(after)
            items.append(after)
        return Book(items=tuple(items))

    await _change_book(store, write)
    return updated[0] if updated else None
