"""The schedules whose runs keep finding nothing new, and the offer to run them only when something changed (item 2362).

Each run a schedule's firing starts writes, as it ends, to that schedule's row of ends (the newest :data:`LOOKED`,
:func:`note_end`): whether its finish said it found nothing new (item 880's ``nothing_new``), and what outside it read,
told from its tool calls, not from its words (:func:`end_of`): the mail of the accounts signed in (``mail_*``), the
pages it opened (``browser_open``, ``browser_new_tab``, ``web_fetch``), or anything a watched source cannot stand for:
every tool that is not one of those, the browser's reads or one known to read nothing outside (:data:`_INSIDE_TOOLS`),
so a search, a calendar, Safari, the Mac's apps, a connected server's tool, a helper, a sign-in, a click or a form in a
page, and a tool added later. The run is written to the schedule that fired it, not found by its chat afterwards:
several schedules can share one chat.

:func:`suggestion_of` offers watched sources (item 2138) for a repeating, switched-on schedule whose firings run a
model, that watches nothing and runs no check (item 1855), once at least :data:`QUIET_LEAST` of its last :data:`LOOKED`
runs found nothing new and the sources fit what those runs read (:func:`fitting_sources`): ``mail`` when every one read
mail and nothing else outside, the pages they opened when every one opened pages and nothing else outside and they were
:data:`~dotagent.scheduler.watch.MOST_SOURCES` at most. The owner's tap sets them, as Schedules › edit › "Run only when
something changed" does; a dismissal is kept, and that schedule is not offered again. Nothing here changes a schedule.

A command a run ran in the shell, in code or in a terminal is not read for what it fetched: a run that read the web that
way and said nothing new may be offered the pages it opened, or mail. A finish that said "nothing new" counts whether or
not its run read content third parties can author (item 880 does not believe such a run to keep its end quiet): here the
most it does is put an offer in front of the owner.
"""

from collections.abc import Sequence
from typing import Literal

from pydantic import ValidationError

from dotagent.core.errors import InvalidValueError, NotFoundError, StoreError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.scheduler.notices import finish_said_nothing_new
from dotagent.scheduler.watch import MOST_SOURCES, WATCH_MAIL, watch_source
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, RunRecord, ScheduleRecord

# The runs of a schedule looked at, and how many of them must have found nothing new for the offer.
LOOKED: int = 6
QUIET_LEAST: int = 4
_KEY: str = "scheduler.idle."
# The tool calls of a run read for what it read: with this many or more, the run counts as one that read something else.
_CALLS_READ: int = 2000
_MAIL_PREFIX: str = "mail_"
_PAGE_TOOLS: frozenset[str] = frozenset({"browser_open", "browser_new_tab", "web_fetch"})
# The browser's tools that only read the page a run opened. Any other one acts in it (a click, a form, a script, a tab
# switched to, a sign-in): a run that did is working a page, often one it is signed in to, which a watched source reads
# without its session, as a sign-in form that never changes.
_BROWSER_READS: frozenset[str] = frozenset(
    {
        "browser_read_text",
        "browser_snapshot",
        "browser_links",
        "browser_find",
        "browser_extract",
        "browser_screenshot",
        "browser_wait_text",
        "browser_scroll",
        "browser_close_tab",
    }
)
# The tools that read nothing from outside this Mac and Dot's own store, or whose reads are not looked into (the shell,
# code and a terminal, as the module says): they say nothing of the run's sources. Every tool not named here, beside the
# mail's, the pages' and the browser's reads, counts as a read a watched source cannot stand for: a search, a crawl, a
# calendar, contacts, Safari, the Mac's apps, the phone, a chat, a video, a connected server's tool, a helper or a bot
# the run handed work to, and any tool added after this list.
_INSIDE_TOOLS: frozenset[str] = frozenset(
    {
        "finish",
        "shell",
        "code_run",
        "terminal_open",
        "terminal_read",
        "terminal_send",
        "terminal_close",
        "read_file",
        "write_file",
        "edit_file",
        "find_files",
        "search_files",
        "list_dir",
        "memory_search",
        "memory",
        "recall",
        "notify",
        "skill",
        "skill_save",
        "use_tools",
        "find_help",
        "wait_until",
        "update_plan",
        "mark_plan_step",
        "todo_add",
        "todo_drop",
        "write_notes",
        "add_proof",
        "schedule_list",
        "schedule_create",
        "schedule_delete",
        "schedule_watch",
        "show_cards",
        "show_page",
    }
)

type SourceKind = Literal["mail", "page"]


class ToolCall(FrozenModel):
    """A tool a run called and its arguments."""

    tool: str
    args: JsonObject


class RunEnd(FrozenModel):
    """How one run of a schedule's firings ended: whether it finished done saying it found nothing new, and what outside
    it read: ``mail``, the ``pages`` it opened, and ``other`` for anything a watched source cannot stand for."""

    run_id: str
    nothing_new: bool
    mail: bool
    pages: tuple[str, ...]
    other: bool


class IdleState(FrozenModel):
    """What a schedule keeps for the offer: the ends of its newest runs, oldest first, and whether the owner dismissed
    the offer."""

    ends: tuple[RunEnd, ...] = ()
    dismissed: bool = False


NO_IDLE: IdleState = IdleState()


class IdleSuggestion(FrozenModel):
    """The offer for one schedule: ``quiet`` of its last ``looked`` runs found nothing new; ``sources`` would wake it,
    of ``kind``."""

    schedule_id: str
    name: str
    quiet: int
    looked: int
    sources: tuple[str, ...]
    kind: SourceKind


def _page(call: ToolCall) -> str | None:
    """The address ``call`` opened, as a watched source; ``None`` when it named none a watched source can be."""
    url: object = call.args.get("url")
    if not isinstance(url, str):
        return None
    try:
        return watch_source(url)
    except InvalidValueError:
        return None


def end_of(run_id: str, nothing_new: bool, calls: Sequence[ToolCall], complete: bool) -> RunEnd:
    """The end of the run ``run_id`` from its tool ``calls``; ``complete`` is false when they are not all of them, and
    the run then counts as one that read something else."""
    mail: bool = False
    pages: list[str] = []
    other: bool = not complete
    for call in calls:
        if call.tool.startswith(_MAIL_PREFIX):
            mail = True
        elif call.tool in _PAGE_TOOLS:
            page: str | None = _page(call)
            if page is None:
                other = True
            elif page not in pages:
                pages.append(page)
        elif call.tool not in _INSIDE_TOOLS and call.tool not in _BROWSER_READS:
            other = True
    return RunEnd(run_id=run_id, nothing_new=nothing_new, mail=mail, pages=tuple(pages), other=other)


def with_end(state: IdleState, end: RunEnd) -> IdleState:
    """``state`` with ``end`` as its newest run, the newest :data:`LOOKED` kept."""
    return state.model_copy(update={"ends": (*state.ends, end)[-LOOKED:]})


def fitting_sources(ends: Sequence[RunEnd]) -> tuple[tuple[str, ...], SourceKind] | None:
    """The watched sources that stand for what the runs of ``ends`` read, with their kind: ``mail`` when each read mail
    and nothing else outside; the pages they opened when each opened pages and nothing else outside and they are
    :data:`MOST_SOURCES` at most; ``None`` otherwise (a run that read nothing outside, or a mix)."""
    if not ends or any(end.other for end in ends):
        return None
    if all(end.mail and not end.pages for end in ends):
        return (WATCH_MAIL,), "mail"
    if any(end.mail or not end.pages for end in ends):
        return None
    pages: list[str] = []
    for end in ends:
        pages.extend(page for page in end.pages if page not in pages)
    return (tuple(pages), "page") if len(pages) <= MOST_SOURCES else None


def _offered(record: ScheduleRecord) -> bool:
    """Whether ``record`` is a schedule a watched source could be offered for: repeating, switched on, its firings a
    model's run, nothing watched and no check run first."""
    options = record.options
    return (
        record.cron is not None
        and record.enabled
        and options.command is None
        and options.precheck is None
        and not options.watch
    )


def suggestion_of(record: ScheduleRecord, state: IdleState) -> IdleSuggestion | None:
    """The offer for ``record`` from ``state``, or ``None``: not dismissed, a schedule it fits (:func:`_offered`), at
    least :data:`QUIET_LEAST` of :data:`LOOKED` runs that found nothing new, and sources that fit what they read."""
    if state.dismissed or not _offered(record) or len(state.ends) < LOOKED:
        return None
    quiet: int = sum(1 for end in state.ends if end.nothing_new)
    if quiet < QUIET_LEAST:
        return None
    fits: tuple[tuple[str, ...], SourceKind] | None = fitting_sources(state.ends)
    if fits is None:
        return None
    sources, kind = fits
    return IdleSuggestion(
        schedule_id=record.id, name=record.name, quiet=quiet, looked=len(state.ends), sources=sources, kind=kind
    )


# ----- the state in the store --------------------------------------------------------------------------------------


def _key(schedule_id: str) -> str:
    return f"{_KEY}{schedule_id}"


def _state_of(key: str, stored: str | None) -> IdleState:
    """The row of ends stored under ``key``; a :class:`StoreError` naming the key when it cannot be read."""
    if stored is None:
        return NO_IDLE
    try:
        return IdleState.model_validate_json(stored)
    except ValidationError as error:
        raise StoreError(
            "a schedule's row of ends for the offer to watch a source cannot be read; delete the key to start it again",
            {"key": key, "error": str(error)},
        ) from error


def _stored(state: IdleState) -> str:
    return dumps_compact(state.model_dump(mode="json"))


def _call(event: EventRecord) -> ToolCall:
    """The tool and the arguments of a ``tool_call`` event; arguments that are no object read as none."""
    tool: object = event.data.get("tool")
    args: object = event.data.get("args")
    return ToolCall(tool=tool if isinstance(tool, str) else "", args=args if isinstance(args, dict) else {})


async def read_idle(store: Store, schedule_id: str) -> IdleState:
    """What the schedule ``schedule_id`` keeps for the offer; nothing for one whose firings never ended a run."""
    key: str = _key(schedule_id)
    return _state_of(key, await store.kv_get(key))


async def note_end(store: Store, schedule_id: str, finished: RunRecord) -> None:
    """Write the end of ``finished``, a run of a firing of ``schedule_id``, to the schedule's row of ends; nothing stays
    for a schedule deleted while the run worked, whose row went with it: the row is taken away again when the schedule
    is gone after the write."""
    nothing_new: bool = finished.status == "done" and await finish_said_nothing_new(store, finished.id)
    events: list[EventRecord] = await store.events_of_kind(finished.id, "tool_call", _CALLS_READ)
    end: RunEnd = end_of(finished.id, nothing_new, [_call(event) for event in events], len(events) < _CALLS_READ)
    key: str = _key(schedule_id)
    await store.kv_update(key, lambda stored: _stored(with_end(_state_of(key, stored), end)))
    try:
        await store.get_schedule(schedule_id)
    except NotFoundError:
        await store.kv_delete(key)


async def dismiss(store: Store, schedule_id: str) -> None:
    """Keep the owner's dismissal of the offer for ``schedule_id``, which must exist; it is not offered again."""
    await store.get_schedule(schedule_id)
    key: str = _key(schedule_id)
    await store.kv_update(key, lambda stored: _stored(_state_of(key, stored).model_copy(update={"dismissed": True})))


async def taken(store: Store, schedule_id: str) -> None:
    """The offer for ``schedule_id`` was taken: its row of ends starts again, so sources removed later are not offered
    at once on ends from before them."""
    key: str = _key(schedule_id)
    await store.kv_update(key, lambda stored: _stored(_state_of(key, stored).model_copy(update={"ends": ()})))


async def forget_idle(store: Store, schedule_id: str) -> None:
    await store.kv_delete(_key(schedule_id))


async def idle_suggestion(store: Store, schedule_id: str) -> IdleSuggestion | None:
    """The offer for the schedule ``schedule_id`` now, which must exist, or ``None``."""
    return suggestion_of(await store.get_schedule(schedule_id), await read_idle(store, schedule_id))


async def idle_suggestions(store: Store) -> tuple[IdleSuggestion, ...]:
    """The offers there are now, in the order the store lists the schedules."""
    found: list[IdleSuggestion] = []
    for record in await store.list_schedules():
        offer: IdleSuggestion | None = suggestion_of(record, await read_idle(store, record.id))
        if offer is not None:
            found.append(offer)
    return tuple(found)
