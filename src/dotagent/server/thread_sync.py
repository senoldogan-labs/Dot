"""What a client needs to keep a chat, and the list of chats, the same as the daemon's (item 1686): a view read
whole, a revision that says when to read it again, and one stream per chat.

- ``GET /api/threads/{id}/view``: the chat's small state at its ``revision`` (:class:`ThreadView`): the chat, its
  newest runs, the newest run's page and the tail of its events, its queue, the asks waiting for the owner, its helpers
  (runs of other chats its runs started) with what each does now, its schedules, its reactions, its drafts, its
  terminal sessions, the work orders its runs handed out, and the runs and queued messages of its tasks (its lanes, item
  4043), which stand in the chat. The revision is read first, so a change made while the view is read moves it past the
  one given; a view read beside a write that was taken back is read again (item 3641).
- ``GET /api/threads/view``: the chats with their revisions, how many asks wait in each and the newest ask's kind
  and short topic (:class:`ThreadsView`).
- ``GET /api/threads/{id}/stream``: the events of the chat's runs and of their helpers, each run from the client's
  own cursor (``cursors``), runs that start later in the chat and helpers they start on the same stream, never ended
  by a run's end; ``thread_changed`` each time the chat's revision moves, and ``synchronized`` once every run it
  follows was sent up to its stored tail. A client that draws no words being written is sent only some of their
  batches (:mod:`dotagent.server.live_words`, item 4254). One that asks for it is sent the newest events of a long run
  first and the older ones after ``synchronized`` (:mod:`dotagent.server.history_fill`, item 4445).
- ``GET /api/threads/stream``: ``synchronized`` first, with the newest revision of any chat once the stream hears every
  change; then the lifecycle kinds of ``/api/stream`` and ``thread_changed`` of every chat, a deleted one among them;
  never a run's own events.

The revision is moved by the store's triggers (:mod:`dotagent.store.revisions`), whichever process writes; the
daemon reads the chats whose revision moved every :data:`WATCH_S` (:func:`watch_revisions`) and tells them on its bus
as ``thread_changed``, a live event. The new streams write a keepalive every :data:`HEARTBEAT_S`, so a client may take
one silent for 12 s as broken. ``docs/phone.md`` holds the contract; ``docs/schemas/thread-sync.schema.json`` is
its schema, which a test keeps equal to these models.
"""

import asyncio
import json
import re
import sqlite3
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass
from typing import Literal

from pydantic import Field, JsonValue

from dotagent.agent.helper_reports import DetachedHelper, kept_detached
from dotagent.agent.lanes import ChatTask
from dotagent.agent.manager import RunManager
from dotagent.agent.pages import PAGE_EVENT
from dotagent.core.errors import DotError, InvalidValueError, NotFoundError
from dotagent.core.first_word import FIRST_DELTA_SENT, mark_run
from dotagent.core.logs import get_logger
from dotagent.core.text import truncate_middle
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.events import DELTA_EVENT, RUN_STARTS, SYSTEM_RUN_ID, EventBus, Subscription
from dotagent.events import THREAD_CHANGED_EVENT as THREAD_CHANGED_EVENT
from dotagent.llm.router import ModelRef, parse_model_ref
from dotagent.llm.types import Effort
from dotagent.notify.live_now import LiveNow, live_now
from dotagent.phone.asks import PhoneLink
from dotagent.scheduler.loops import is_loop
from dotagent.scheduler.plans import schedule_order
from dotagent.server import APP_MESSAGE_SOURCES
from dotagent.server.context import ServerContext
from dotagent.server.history_fill import HISTORY_SENT_EVENT, HistoryFill, HistorySent
from dotagent.server.live_words import WordSigns
from dotagent.server.routes_data import thread_automations
from dotagent.server.routes_queue import queue_view, queued_views
from dotagent.server.routes_runs import run_detail
from dotagent.server.stream import (
    FLUSH_S,
    KEEPALIVE,
    LIFECYCLE_KINDS,
    RESYNC,
    UNREAD_BY_PAGES,
    EventReader,
    SentEvents,
    encode_event,
    stored_events,
)
from dotagent.server.views import (
    ChatTaskView,
    QueuedMessageView,
    QueueView,
    RunDetail,
    TaskState,
    TasksView,
    TerminalView,
    ThreadAutomation,
)
from dotagent.store.db import Store
from dotagent.store.models import (
    DOT_AGENT,
    DOT_AGENT_ID,
    WORKING_STATUSES,
    ApprovalRecord,
    BranchOrigin,
    DraftRecord,
    EventRecord,
    ListedHelper,
    QueuedMessage,
    ReactionRecord,
    RunRecord,
    RunStatus,
    ScheduleRecord,
    ThreadRecord,
    ThreadRevision,
    ThreadSummary,
    WorkOrderRecord,
    WorkOrderStatus,
)
from dotagent.tools.cards import CARDS_EVENT

log = get_logger(__name__)

SYNCHRONIZED_EVENT: str = "synchronized"
# How often the daemon reads the chats whose revision moved, as often as it relays the runs of dotx commands.
WATCH_S: float = 0.5
# The keepalive of the new streams: a client takes one silent for 12 s as broken (two missed and some room).
HEARTBEAT_S: float = 5.0
QUIET_HEARTBEAT_S: int = 30
STREAM_HEARTBEAT_HEADER: str = "X-Dot-Heartbeat"
PHONE_ASK_READY_EVENT: str = "phone_ask_ready"
# The words being written (``delta``, id 0) of the chat's stream go out at most this often, the tokens that came
# meanwhile joined into one frame (item 1926): a phone's radio and CPU wake about twelve times a second while a model
# writes, not once a token, and the frames' own bytes are paid once for several tokens.
DELTA_BATCH_S: float = 0.08
# The most runs a view holds, and the most events of its newest run.
MOST_RUNS: int = 50
# The most runs of the chat's tasks a view holds (item 4043): a page that would hold more begins at a later run of
# the chat's own, so that the rest is a page back (:func:`lane_page`).
MOST_LANE_RUNS: int = 200
NEWEST_EVENTS: int = 200
# Side starts and hold changes have their own budget, including the holds kept with their releases (item 4183).
MOST_TASK_TRANSITIONS: int = 200
# The most helper runs a view lists, the newest first: a view is built again on every sync of the chat, reads each
# working helper's newest step, and keeps one helper per helper's chat (:func:`one_per_chat`), so it needs the newest
# runs alone.
MOST_HELPERS: int = 50
# The most work orders a view lists, the newest: more than a chat's open ones can be (item 4095).
MOST_ORDERS: int = 50
# A helper of a chat is at work while its status is one of these.
_WORKING: frozenset[str] = frozenset(WORKING_STATUSES)


class ThreadViewQuery(FrozenModel):
    tail: int = Field(default=20, ge=1, le=MOST_RUNS)
    before: str | None = Field(default=None, max_length=100)


class ThreadsViewQuery(FrozenModel):
    limit: int = Field(default=100, ge=1, le=500)


class ThreadStreamQuery(FrozenModel):
    # ``run_a:120,run_b:98``: the newest event id the client holds of each run it shows (:func:`parse_cursors`).
    cursors: str = Field(default="", max_length=4000)


class ThreadChanged(FrozenModel):
    """The data of ``thread_changed``: the chat's revision moved to ``revision``, or it was ``deleted`` at it."""

    thread_id: str
    revision: int
    deleted: bool


class Synchronized(FrozenModel):
    """The data of ``synchronized``: the stream sent every run it follows up to its stored tail, but for the older
    events a ``history_sent`` before it says are still to come; ``runs`` is the newest event id sent of each (absent for
    one that has none yet), ``revision`` the chat's revision then. The list's stream begins with one: the newest
    revision of any chat, and no runs."""

    revision: int
    runs: dict[str, int]


class HelperStep(FrozenModel):
    """What a helper does now, from its newest stored tool call or reply: the tool (empty for a reply), a short target
    from the call's arguments (a command, an address, a path, a query), the plain line the Live Activity says for it
    ("Running a command"; empty for a call that says nothing) and when it began."""

    tool: str
    target: str
    line: str
    at: float


class HelperView(FrozenModel):
    """A run that a run of the chat started on its behalf, in a chat of its own (``thread_id``), as a list of helpers
    shows it: ``title``, the first sentence of its goal with no ids in it; its status, start and end; ``provider``,
    ``model`` and ``effort``; ``step``, what it does now while it works (``None`` once it ended or before its first);
    ``blocking``, whether the run that started it waits for it (``False`` for one let go to work in the background, or
    one that ended); and ``stop``, the call that stops it (``POST``). ``agent_name`` is the name of the bot a message
    started this run with (item 2738, its ``run_queued``'s), which the phone says its failed or stopped run by; ``None``
    for a helper that is no bot's message, an agent's own run's helper among them (item 553)."""

    run_id: str
    parent_run_id: str | None
    thread_id: str
    agent_id: str | None
    agent_name: str | None
    title: str
    status: RunStatus
    started_at: float
    finished_at: float | None
    provider: str
    model: str
    effort: Effort | None
    step: HelperStep | None
    blocking: bool
    stop: str


class BackgroundWork(FrozenModel):
    """Something that works for the chat with no run of it waiting: a ``helper`` let go to the background, a ``command``
    of its terminal sessions run in the background, or its ``loop`` (a repeating schedule of the chat); ``id`` is the
    run's, the session's or the schedule's. A command's ``title`` is the few words its model gave it, else the command
    itself, which ``command`` holds whole (item 4413; ``None`` for the other kinds)."""

    kind: Literal["helper", "command", "loop"]
    id: str
    title: str
    command: str | None = None
    started_at: float


class OrderRow(FrozenModel):
    """A work order a run of the chat handed out, as the chat's card lists it (item 4095): where it stands, who has it
    and ``try_thread_id``, the chat of its newest attempt (``None`` before the first, or once that run is gone).
    ``title`` is ``None`` for an order that read outside content: its words are not shown as Dot's own, as the manager
    review's card does not show them. ``run_id`` is the run that handed it out; ``handed_at`` and ``changed_at`` when
    it was handed out and last moved."""

    id: str
    title: str | None
    status: WorkOrderStatus
    agent_id: str
    agent_name: str
    run_id: str | None
    try_thread_id: str | None
    handed_at: float
    changed_at: float


class ThreadView(FrozenModel):
    """A chat's small state at ``revision`` (module docstring). ``runs`` are its newest runs, oldest first, and
    ``older`` whether older ones are left (read them with ``before``); ``newest`` is the chat's newest run's page,
    ``newest_events`` the tail of its events (``newest_events_cut`` when older ones were left out), from which its
    cursor goes on; both are empty (``None``, no events) for a page of older runs read with ``before``.
    ``shown_events`` holds what the runs in this window showed in the conversation, independent of stream cursors:
    their page references and the card events that hold a chart, products or a social post. ``branched_from`` is where a
    chat started from an answer came from (item 2864), ``None`` for any other.

    ``lane_runs`` are the top-level runs of the chat's tasks (its lanes, item 4043) that were at work within this
    page's time, oldest first (a long one may be on two pages), whose ``shown_events`` also hold the files their
    message carried, the owner's words steered into them, their pictures and their end. ``lane_queue`` holds the
    owner's messages waiting in the tasks' queues, and ``lane_queue_held`` the threads of those tasks whose queue
    waits for the owner's Resume. All are empty in a task's own view."""

    revision: int
    thread: ThreadRecord
    summary: ThreadSummary | None
    runs: list[RunRecord]
    older: bool
    newest: RunDetail | None
    newest_events: list[EventRecord]
    newest_events_cut: bool
    shown_events: list[EventRecord] = Field(default_factory=list)
    branched_from: BranchOrigin | None = None
    queue: QueueView
    asks: list[ApprovalRecord]
    helpers: list[HelperView]
    background: list[BackgroundWork]
    schedules: list[ThreadAutomation]
    reactions: list[ReactionRecord]
    drafts: list[DraftRecord]
    terminals: list[TerminalView]
    # The tasks of the chat (item 2013): of the chat this thread is, or is a lane of; none while it has no lane.
    tasks: TasksView
    # The work orders the chat's runs handed out, the newest :data:`MOST_ORDERS`, oldest first (item 4095).
    orders: list[OrderRow] = Field(default_factory=list)
    lane_runs: list[RunRecord] = Field(default_factory=list)
    lane_queue: list[QueuedMessageView] = Field(default_factory=list)
    lane_queue_held: list[str] = Field(default_factory=list)


class AskPreview(FrozenModel):
    """What a chat's newest waiting ask wants, for the home's waiting band (item 3590): its kind (a question, or
    anything else as an approval) and a question's short topic from its header, empty when it has none."""

    kind: Literal["question", "approval"]
    topic: str = ""


class ThreadRow(FrozenModel):
    """A chat of the list, its revision and how many asks wait in it (a helper's among them); ``helpers``, how many of
    its helpers its run waits on, at work; ``background``, what works for it with no run of it waiting (its view's
    :class:`BackgroundWork`), so that a row says it waits on helpers or on that work (item 1920); ``ask``, what the
    newest waiting ask wants (item 3590), absent when none waits or from an older daemon. A helper's start and
    end, one let go, a background command and a loop each move the chat's revision, so the list's refresh tells them."""

    summary: ThreadSummary
    revision: int
    asks: int
    helpers: int
    background: list[BackgroundWork]
    ask: AskPreview | None = None


class ThreadsView(FrozenModel):
    """The chats as the sidebar lists them; ``revision`` is the newest of any chat's when they were read."""

    revision: int
    threads: list[ThreadRow]


# A helper's title: the first sentence of its goal, cut at a word, with the ids of Dot's records taken out.
_TITLE_CHARS: int = 80
_RECORD_ID: re.Pattern[str] = re.compile(r"\b[a-z]{2,4}_[a-z0-9]{8}_[0-9a-f]{6}\b")
_BEFORE_MARK: re.Pattern[str] = re.compile(r"\s+([.,;:!?])")
_SENTENCE_END: re.Pattern[str] = re.compile(r"(?<=[.!?])\s|\n")
# A one-word label the goal opens with ("Task:", "Görev:"): the title is what follows it.
_LEADING_LABEL: re.Pattern[str] = re.compile(r"^\s*\w+:\s+(?=\S)")
# The head of a work order's attempt ("Work order wo_…: <its title>", ``orders.attempt_goal``): the order's title
# follows it.
_ORDER_HEAD: re.Pattern[str] = re.compile(r"^\s*Work order [a-z]{2,4}_[a-z0-9]{8}_[0-9a-f]{6}:\s+(?=\S)")
# The arguments a step's target is read from, the first that is there.
_TARGET_KEYS: tuple[str, ...] = ("command", "url", "path", "file", "query", "goal", "name")
_TARGET_CHARS: int = 80


def helper_title(goal: str) -> str:
    """A helper's title for a list (item 1686): the first sentence of its goal, a label it opens with ("Task: ...")
    left out and its first letter made capital, the ids of Dot's records (``run_...``, ``thr_...``) taken out, at most
    :data:`_TITLE_CHARS` cut at a word. A work order's attempt is titled by the order's title, not "Work order"."""
    unlabelled: str = _LEADING_LABEL.sub("", _ORDER_HEAD.sub("", goal.strip(), count=1), count=1)
    first: str = _SENTENCE_END.split(unlabelled, maxsplit=1)[0]
    words: str = _BEFORE_MARK.sub(r"\1", " ".join(_RECORD_ID.sub("", first).split()))
    words = words[:1].upper() + words[1:]
    if len(words) <= _TITLE_CHARS:
        return words
    return words[: _TITLE_CHARS - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def step_of(event: EventRecord) -> HelperStep:
    """What a stored tool call or reply says the helper does: the tool and a short target from its arguments, and the
    line the Live Activity says for it."""
    named: object = event.data.get("tool")
    tool: str = named if isinstance(named, str) else ""
    target: str = ""
    args: object = event.data.get("args")
    if isinstance(args, dict):
        for key in _TARGET_KEYS:
            value: object = args.get(key)
            if isinstance(value, str) and value.strip():
                target = truncate_middle(" ".join(value.split()), _TARGET_CHARS)
                break
    now: LiveNow | None = live_now(event)
    return HelperStep(tool=tool, target=target, line="" if now is None else now.line, at=event.ts)


class ThreadSyncContract(FrozenModel):
    """The root of the contract's schema file (``docs/schemas/thread-sync.schema.json``), never sent: what
    ``/threads/{id}/view`` (``thread_view``) and ``/threads/view`` (``threads_view``) answer, the data of every frame
    of the two streams (``stream_event``, an event as ``/runs/{id}/stream`` sends it), and the data of the three
    kinds of the thread stream's own (``thread_changed``, ``synchronized``, ``history_sent``)."""

    thread_view: ThreadView
    threads_view: ThreadsView
    stream_event: EventRecord
    thread_changed: ThreadChanged
    synchronized: Synchronized
    history_sent: HistorySent


def contract_schema() -> str:
    """The contract's JSON schema as the schema file holds it."""
    schema: JsonObject = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$comment": (
            "Made by scripts/thread_sync_schema.py from dotagent.server.thread_sync (item 1686); "
            f"stream kinds of the thread stream's own: {THREAD_CHANGED_EVENT}, {SYNCHRONIZED_EVENT}, "
            f"{HISTORY_SENT_EVENT}; "
            f"keepalive every {HEARTBEAT_S:g} s."
        ),
        **ThreadSyncContract.model_json_schema(mode="serialization"),
    }
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# The id a stored page gets (`Store.add_shown_page`): "page_" and 18 random bytes, URL-safe base64.
_PAGE_ID: re.Pattern[str] = re.compile(r"page_[A-Za-z0-9_-]{24}")


def shown_in_conversation(events: list[EventRecord]) -> list[EventRecord]:
    """The events a phone draws in the conversation of a run whose events it has not read, from
    :meth:`Store.shown_events_for_runs`: the page references whose id is shaped as a stored page's (a malformed one is
    dropped here, not sent to every client), the card events, which that query already narrowed to those holding a
    chart, products or a social post. Every other kind is left out."""
    return [
        event
        for event in events
        if event.kind == CARDS_EVENT or (event.kind == PAGE_EVENT and _is_page_reference(event.data))
    ]


def _is_page_reference(data: JsonObject) -> bool:
    page: JsonValue = data.get("page_id")
    return isinstance(page, str) and _PAGE_ID.fullmatch(page) is not None


def lane_page(
    runs: Sequence[RunRecord], older: bool, lanes: Sequence[RunRecord], most: int
) -> tuple[list[RunRecord], bool, list[RunRecord]]:
    """The page of a chat's ``runs`` (oldest first, ``older`` when older ones are left) and of its tasks' ``lanes``
    at work within it: the three as they are while there are ``most`` lanes or fewer, else the page begun at the
    first run of the chat whose lanes are that few, the newest run at the latest, and older then, so that what was
    cut is a page back. Pure."""
    start: int = 0
    kept: list[RunRecord] = list(lanes)
    while len(kept) > most and start < len(runs):
        began: float = runs[start].created_at
        kept = [lane for lane in lanes if lane.finished_at is None or lane.finished_at >= began]
        if len(kept) <= most or start == len(runs) - 1:
            break
        start += 1
    return list(runs[start:]), older or start > 0 or len(kept) < len(lanes), kept


async def _lane_queue(ctx: ServerContext, chat: ThreadRecord) -> list[QueuedMessageView]:
    """The owner's messages waiting in the queues of the tasks of ``chat`` (item 4043): a reaction's follow-up and
    an answer to a card are no message of theirs."""
    waiting: list[QueuedMessage] = [
        message
        for message in await ctx.runtime.store.list_lane_queued(chat.id)
        if message.source in APP_MESSAGE_SOURCES and message.follow_up is None and message.answers is None
    ]
    return await queued_views(ctx, chat, waiting)


async def _held_tasks(store: Store, waiting: list[QueuedMessageView]) -> list[str]:
    """The tasks with a message in ``waiting`` whose queue waits for the owner's Resume. One held for a free place, or
    until the run that goes on after a cut-off ends, starts by itself."""
    tasks: list[str] = list(dict.fromkeys(message.thread_id for message in waiting))
    return [task for task in tasks if await store.queue_hold_reason(task) == "owner"]


def terminals_of(ctx: ServerContext, thread_id: str) -> list[TerminalView]:
    return [
        TerminalView(
            id=session.id,
            command=session.shown,
            background=session.background,
            started_at=session.started_at,
            ended=session.ended,
            exit_status=session.exit_status,
        )
        for session in ctx.runtime.terminals.sessions(thread_id)
    ]


async def chat_orders(store: Store, thread_id: str) -> list[OrderRow]:
    """The chat's work orders as its card lists them (:class:`OrderRow`)."""
    found: list[tuple[WorkOrderRecord, str | None]] = await store.thread_work_orders(thread_id, MOST_ORDERS)
    if not found:
        return []
    names: dict[str, str] = {agent.id: agent.name for agent in await store.list_agents()}
    return [
        OrderRow(
            id=order.id,
            title=None if order.tainted else order.title,
            status=order.status,
            agent_id=order.agent_id,
            agent_name=names.get(order.agent_id, ""),
            run_id=order.run_id,
            try_thread_id=tried_in,
            handed_at=order.created_at,
            changed_at=order.updated_at,
        )
        for order, tried_in in found
    ]


# A file inside an ask's arguments, as a mail tool carries an attachment: this much base64 and nothing else.
_FILE: re.Pattern[str] = re.compile(r"[A-Za-z0-9+/_-]{8000,}={0,2}")


def _files_named(value: JsonValue) -> JsonValue:
    """``value`` with the size of each file it holds in the file's place (item 4216). Every other text stays whole, as
    the owner decides by it."""
    if isinstance(value, str):
        return f"<{len(value.rstrip('=')) * 3 // 4} bytes>" if _FILE.fullmatch(value) else value
    if isinstance(value, list):
        return [_files_named(item) for item in value]
    if isinstance(value, dict):
        return {key: _files_named(item) for key, item in value.items()}
    return value


def _for_view(asks: Sequence[ApprovalRecord]) -> list[ApprovalRecord]:
    """``asks`` as a chat's view carries them, a file in their arguments by its size (item 4216). The record keeps the
    call whole: a kept step sends from there, and ``GET /api/approvals/{id}`` gives it."""
    return [
        ask.model_copy(update={"args": {key: _files_named(item) for key, item in ask.args.items()}}) for ask in asks
    ]


async def _thread_view(ctx: ServerContext, thread_id: str, tail: int, before: str | None) -> ThreadView:
    """The chat's view (module docstring); ``NotFoundError`` for no chat."""
    store: Store = ctx.runtime.store
    manager: RunManager = ctx.manager
    revision: int = await store.thread_revision(thread_id)
    thread: ThreadRecord = await store.get_thread(thread_id)
    runs, older = await store.thread_runs_window(thread_id, tail, before)
    lanes: list[RunRecord] = []
    lane_queue: list[QueuedMessageView] = []
    if thread.lane_of is None:
        upper: float | None = None if before is None else (await store.get_run(before)).created_at
        lower: float | None = runs[0].created_at if older else None
        runs, older, lanes = lane_page(
            runs, older, await store.lane_runs_window(thread_id, lower, upper), MOST_LANE_RUNS
        )
        lane_queue = await _lane_queue(ctx, thread)
    newest: RunDetail | None = None
    events: list[EventRecord] = []
    if before is None and runs:
        newest = await run_detail(ctx, runs[-1].id)
        events = await store.list_events_tail_without(runs[-1].id, NEWEST_EVENTS + 1, UNREAD_BY_PAGES)
    helpers: list[HelperView] = await _helpers(ctx, thread_id)
    automations: list[ThreadAutomation] = await thread_automations(ctx, thread_id)
    loops = [item.schedule.record for item in automations if item.loop and item.schedule.record.enabled]
    background: list[BackgroundWork] = _background(ctx, thread_id, _released_work(helpers), loops)
    summary: ThreadSummary | None = await store.thread_summary(thread_id, ctx.runtime.config.scheduler.same_chat)
    window = [run.id for run in (*runs, *lanes)]
    return ThreadView(
        revision=revision,
        thread=thread,
        summary=None if summary is None else manager.as_shown_thread(summary),
        runs=[manager.as_shown(run) for run in runs],
        older=older,
        newest=None if newest is None else newest.model_copy(update={"questions": _for_view(newest.questions)}),
        newest_events=events[-NEWEST_EVENTS:],
        newest_events_cut=len(events) > NEWEST_EVENTS,
        shown_events=sorted(
            [
                *shown_in_conversation(await store.shown_events_for_runs(window, PAGE_EVENT, CARDS_EVENT)),
                *await store.task_transitions_for_runs(window, MOST_TASK_TRANSITIONS),
                *await store.lane_events_for_runs([run.id for run in lanes]),
            ],
            key=lambda event: event.id,
        ),
        branched_from=await store.branch_origin(thread_id),
        queue=await queue_view(ctx, thread_id),
        asks=_for_view(await store.thread_asks(thread_id)),
        helpers=helpers,
        background=background,
        schedules=automations,
        reactions=await store.thread_reactions(thread_id),
        drafts=await store.thread_drafts(thread_id),
        terminals=terminals_of(ctx, thread_id),
        tasks=await tasks_view(ctx, thread_id),
        orders=await chat_orders(store, thread_id),
        lane_runs=[manager.as_shown(run) for run in lanes],
        lane_queue=lane_queue,
        lane_queue_held=await _held_tasks(store, lane_queue),
    )


async def requested_thread_view(ctx: ServerContext, thread_id: str, query: ThreadViewQuery) -> ThreadView:
    """The view asked for, of what is committed alone (:meth:`Store.read_committed`)."""
    store: Store = ctx.runtime.store
    return await store.read_committed(lambda: _thread_view(ctx, thread_id, query.tail, query.before))


async def _task_waits_for_owner(store: Store, task: ChatTask) -> bool:
    """Whether the task waits for the owner, as the chat shows it: a card of its run or of a helper's may be there while
    the run still says that it works (item 4213)."""
    if task.at_work:
        return task.status == "blocked" or any(
            card.status == "pending" for card in await store.thread_asks(task.thread_id)
        )
    return task.asked is not None


async def tasks_view(ctx: ServerContext, thread_id: str) -> TasksView:
    """The tasks of the chat of ``thread_id`` (item 2013): the chat's own and its lanes', each working, waiting for
    the owner or ended; none while the chat has no lane. ``NotFoundError`` for no thread."""
    store: Store = ctx.runtime.store
    thread: ThreadRecord = await store.get_thread(thread_id)
    chat: ThreadRecord = thread if thread.lane_of is None else await store.get_thread(thread.lane_of)
    tasks: list[ChatTaskView] = []
    found: list[ChatTask] = await ctx.manager.tasks_of_chat(chat.id)
    unread: set[str] = await store.unread_threads([task.thread_id for task in found])
    # Who works on each (item 2760): the bot its newest run is of, by name; Dot for a run of no bot.
    bots: dict[str, str] = {agent.id: agent.name for agent in await store.list_agents()}
    names: dict[str, str] = {DOT_AGENT_ID: DOT_AGENT.name} | bots
    for task in found:
        actor: str = DOT_AGENT_ID if task.agent_id is None else task.agent_id
        lane: ThreadRecord = chat if task.thread_id == chat.id else await store.get_thread(task.thread_id)
        state: TaskState = "working" if task.at_work else "waits" if task.asked is not None else "ended"
        tasks.append(
            ChatTaskView(
                thread_id=task.thread_id,
                title=lane.title,
                run_id=task.newest_run_id,
                status=task.status,
                state=state,
                waiting_for_owner=await _task_waits_for_owner(store, task),
                own=task.thread_id == chat.id,
                agent_id=actor,
                agent_name=names.get(actor),
                unread=task.thread_id in unread,
                end_reason=task.end_reason,
            )
        )
    return TasksView(chat_id=chat.id, chat_title=chat.title, cap=ctx.runtime.config.agent.chat_tasks, tasks=tasks)


def _released_work(helpers: Sequence[HelperView]) -> list[BackgroundWork]:
    """The released helpers shown in the full chat, which also includes each helper's recent step."""
    return [
        BackgroundWork(kind="helper", id=helper.run_id, title=helper.title, started_at=helper.started_at)
        for helper in helpers
        if helper.status in _WORKING and not helper.blocking
    ]


def _background(
    ctx: ServerContext, thread_id: str, helpers: Sequence[BackgroundWork], loops: Sequence[ScheduleRecord]
) -> list[BackgroundWork]:
    """Background work, in display order: released helpers, terminal sessions, then enabled loops."""
    background: list[BackgroundWork] = list(helpers)
    background.extend(
        BackgroundWork(
            kind="command",
            id=session.id,
            title=session.title or session.shown,
            command=session.shown,
            started_at=session.started_at,
        )
        for session in ctx.runtime.terminals.sessions(thread_id)
        if session.background and not session.ended
    )
    background.extend(
        BackgroundWork(kind="loop", id=loop.id, title=loop.name, started_at=loop.created_at) for loop in loops
    )
    return background


@dataclass(frozen=True)
class _ListedWork:
    blocking: int
    released: tuple[BackgroundWork, ...]


def _listed_work(
    manager: RunManager, records: Sequence[ListedHelper], working: set[str], released: set[str]
) -> _ListedWork:
    helpers = one_per_chat([manager.as_shown(record) for record in records])
    return _ListedWork(
        blocking=sum(
            1 for helper in helpers if helper.id not in released and (helper.id in working or helper.status in _WORKING)
        ),
        released=tuple(
            BackgroundWork(kind="helper", id=helper.id, title=helper_title(helper.goal), started_at=helper.created_at)
            for helper in helpers
            if helper.status in _WORKING and helper.id in released
        ),
    )


def one_per_chat[H: (HelperView, ListedHelper)](helpers: Sequence[H]) -> list[H]:
    """``helpers`` (newest first) with one helper per chat a run sent work to (item 2259): a second message to the
    same bot's chat starts another run there, and it is the same helper, not one more (the owner's shot of 2026-11-30:
    three bots read as 13 helpers). Each chat keeps its run at work, else its newest, in the place of its newest.
    Pure."""
    kept: dict[tuple[str | None, str], H] = {}
    for helper in helpers:
        key: tuple[str | None, str] = (helper.parent_run_id, helper.thread_id)
        held: H | None = kept.get(key)
        if held is None or (helper.status in _WORKING and held.status not in _WORKING):
            kept[key] = helper
    return list(kept.values())


async def _helpers(ctx: ServerContext, thread_id: str) -> list[HelperView]:
    """The chat's helpers in chats of their own, newest first (:class:`HelperView`), one per helper's chat
    (:func:`one_per_chat`)."""
    store: Store = ctx.runtime.store
    manager: RunManager = ctx.manager
    working: set[str] = {*manager.active_run_ids(), *manager.elsewhere_run_ids()}
    released: set[str] = {entry.helper_run_id for entry in await kept_detached(store)}
    records: list[RunRecord] = [
        manager.as_shown(record)
        for record in await store.list_thread_helpers(thread_id, MOST_HELPERS)
        if record.thread_id != thread_id
    ]
    # The bots these runs were messages to, in one read (item 2738): the phone says its failed or stopped run by its
    # name, even when the chat's window no longer holds that run's own events.
    names: dict[str, str] = await store.queued_agent_names([record.id for record in records])
    working.update(record.id for record in records if record.status in _WORKING)
    steps = await store.newest_steps([record.id for record in records if record.id in working])
    helpers: list[HelperView] = []
    for helper in records:
        newest: EventRecord | None = steps.get(helper.id)
        ref: ModelRef = parse_model_ref(helper.model)
        helpers.append(
            HelperView(
                run_id=helper.id,
                parent_run_id=helper.parent_run_id,
                thread_id=helper.thread_id,
                agent_id=helper.agent_id,
                agent_name=names.get(helper.id),
                title=helper_title(helper.goal),
                status=helper.status,
                started_at=helper.created_at,
                finished_at=helper.finished_at,
                provider=ref.provider,
                model=ref.model,
                effort=helper.effort,
                step=None if newest is None else step_of(newest),
                blocking=helper.id in working and helper.id not in released,
                stop=f"/api/runs/{helper.id}/cancel",
            )
        )
    return one_per_chat(helpers)


async def threads_view(ctx: ServerContext, limit: int) -> ThreadsView:
    """The list of chats with their revisions and asks, of what is committed alone (:meth:`Store.read_committed`)."""
    return await ctx.runtime.store.read_committed(lambda: _threads_view(ctx, limit))


async def _page_loops(store: Store, rows: Sequence[ThreadSummary]) -> dict[str, list[ScheduleRecord]]:
    """Only the chats whose summaries say they have a loop need schedule rows. The list shows no history, agent,
    command result or schedule description; those belong to the full chat view."""
    records = await store.enabled_repeating_schedules_in_chats([row.id for row in rows if row.loop_cron is not None])
    by_chat: dict[str, list[ScheduleRecord]] = {}
    for record in sorted(records, key=schedule_order):
        if record.thread_id is not None and is_loop(record):
            by_chat.setdefault(record.thread_id, []).append(record)
    return by_chat


async def _threads_view(ctx: ServerContext, limit: int) -> ThreadsView:
    """:func:`threads_view` read once; the revision is read first, as a view's is."""
    store: Store = ctx.runtime.store
    revision: int = await store.newest_thread_revision()
    rows: list[ThreadSummary] = await store.list_thread_summaries(limit, ctx.runtime.config.scheduler.same_chat)
    revisions: dict[str, int] = await store.thread_revisions([row.id for row in rows])
    overview: dict[str, tuple[int, str, str]] = await store.thread_ask_overview()
    detached: list[DetachedHelper] = await kept_detached(store)
    parents = {entry.thread_id for entry in detached}
    released = {entry.helper_run_id for entry in detached}
    working = {*ctx.manager.active_run_ids(), *ctx.manager.elsewhere_run_ids()}
    helpers = await store.listed_helpers_in_chats(
        [row.id for row in rows if row.latest_status in _WORKING or row.id in parents], MOST_HELPERS
    )
    loops = await _page_loops(store, rows)
    threads: list[ThreadRow] = []
    for row in rows:
        if row.id in revisions:
            found: tuple[int, str, str] | None = overview.get(row.id)
            ask: AskPreview | None = AskPreview(kind=found[1], topic=found[2]) if found else None
            work = _listed_work(ctx.manager, helpers.get(row.id, ()), working, released)
            threads.append(
                ThreadRow(
                    summary=ctx.manager.as_shown_thread(row),
                    revision=revisions[row.id],
                    asks=found[0] if found else 0,
                    ask=ask,
                    helpers=work.blocking,
                    background=_background(ctx, row.id, work.released, loops.get(row.id, ())),
                )
            )
    return ThreadsView(revision=revision, threads=threads)


async def watch_revisions(store: Store, bus: EventBus) -> None:
    """Until cancelled, every :data:`WATCH_S`, tell this process's streams the chats whose revision moved since the
    last look, a deleted one among them (``thread_changed``), whichever process wrote; the marks of the deleted chats
    told are removed. A look the store refuses is logged, and the next goes on from where it stopped."""
    seen: int | None = None
    while True:
        try:
            if seen is None:
                seen = await store.newest_thread_revision()
            else:
                seen = await _tell_revisions(store, bus, seen)
        except DotError as exc:
            log.warning("revisions_not_told", after=seen, error=exc.message, context=exc.context)
        except sqlite3.Error as exc:
            log.warning("revisions_not_told", after=seen, error=str(exc), error_type=type(exc).__name__)
        await asyncio.sleep(WATCH_S)


async def _tell_revisions(store: Store, bus: EventBus, after: int) -> int:
    changed: list[ThreadRevision] = await store.thread_revisions_after(after)
    for change in changed:
        told: ThreadChanged = ThreadChanged(
            thread_id=change.thread_id, revision=change.revision, deleted=change.deleted
        )
        await bus.emit(SYSTEM_RUN_ID, THREAD_CHANGED_EVENT, told.model_dump(), False)
    deleted: list[int] = [change.revision for change in changed if change.deleted]
    if deleted:
        await store.forget_deleted_threads(max(deleted))
    return max((change.revision for change in changed), default=after)


def _marker(kind: str, data: JsonObject) -> bytes:
    """A frame of the thread stream's own, shaped as an event (id 0, the system's run) as every frame of it is."""
    return encode_event(EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=time.time(), kind=kind, data=data))


async def _of_chat(store: Store, thread_id: str, run: RunRecord) -> bool:
    """Whether ``run`` is the chat's or one of its helpers' (a run a run of the chat started, in a chat of its own)."""
    if run.thread_id == thread_id:
        return True
    if run.parent_run_id is None:
        return False
    try:
        return (await store.get_run(run.parent_run_id)).thread_id == thread_id
    except NotFoundError:
        return False


async def check_cursors(store: Store, thread_id: str, cursors: Mapping[str, int]) -> None:
    """``NotFoundError`` for a run of ``cursors`` that is neither the chat's nor one of its helpers."""
    for run_id in cursors:
        if not await _of_chat(store, thread_id, await store.get_run(run_id)):
            raise NotFoundError("the chat has no such run", {"thread_id": thread_id, "run_id": run_id})


async def _members(ctx: ServerContext, thread_id: str, cursors: Mapping[str, int]) -> set[str]:
    """The runs the stream follows at its start: those the client named (:func:`check_cursors`), and the chat's runs
    and helpers at work, however many helpers the chat has had."""
    store: Store = ctx.runtime.store
    working: set[str] = {*ctx.manager.active_run_ids(), *ctx.manager.elsewhere_run_ids()}
    family: set[str] = set(cursors)
    for run_id in working - family:
        try:
            run: RunRecord = await store.get_run(run_id)
        except NotFoundError:
            # Deleted with its chat since it was seen at work.
            continue
        if await _of_chat(store, thread_id, run):
            family.add(run_id)
    return family


async def _recover_members(ctx: ServerContext, thread_id: str, family: set[str], opened: float) -> None:
    """Find runs whose starts may have gone missing in a queue drop, even if they already ended."""
    store: Store = ctx.runtime.store
    family.update(await _members(ctx, thread_id, {}))
    recent, _ = await store.thread_runs_window(thread_id, MOST_RUNS, None)
    family.update(run.id for run in recent if run.created_at >= opened)
    for member in tuple(family):
        family.update(child.id for child in await store.list_child_runs(member) if child.created_at >= opened)


async def _legacy_join(store: Store, thread_id: str, family: set[str], event: EventRecord) -> bool:
    """A start from an older writer carries no chat id. Only add it after checking the stored run."""
    if event.kind not in RUN_STARTS or event.data.get("thread_id") is not None:
        return False
    try:
        run: RunRecord = await store.get_run(event.run_id)
    except NotFoundError:
        # Deleted with its chat in the meantime.
        return False
    if run.thread_id != thread_id and run.parent_run_id not in family:
        return False
    family.add(run.id)
    return True


def _delta_sent(event: EventRecord | None) -> None:
    """Mark the first delta of ``event``'s run as sent on the stream (item 3257)."""
    if event is not None and event.kind == DELTA_EVENT:
        mark_run(event.run_id, FIRST_DELTA_SENT)


# How long before its cursor's own event, or before now, an event below the cursor may have been stored and still be
# sent when a phone connects again (item 4225). Such an event was told after the cursor's: those of a run a ``dotx``
# command drives are relayed every ``RELAY_S`` (0.5 s, ``agent/manager.py``), while this process tells its own at once.
# Four such rounds leave room for one that was refused and tried again.
_TOLD_LATE_S: float = 2.0
# While a run of the chat goes on, and this long after the last one ended, everything within the slack is sent: a relay
# that was refused tells an event long after it was stored. What was told cannot decide instead: the bus remembers the
# last 4,096 ids alone, told is not received, and a restart forgets.
_JUST_ENDED_S: float = 60.0


async def _going_or_just_ended(store: Store, thread_id: str, family: set[str], working: set[str], now: float) -> bool:
    """Whether a run of the chat, or a helper of one, goes on (``working``: in this process or a ``dotx`` command's) or
    ended within :data:`_JUST_ENDED_S`. The chat's newest runs and helpers are read beside the ``family`` the stream
    follows, as a helper that just ended is in no family."""
    if family & working:
        return True
    recent, _ = await store.thread_runs_window(thread_id, MOST_RUNS, None)
    records: list[RunRecord] = [*recent, *await store.list_thread_helpers(thread_id, MOST_HELPERS)]
    for run_id in family - {run.id for run in records}:
        try:
            records.append(await store.get_run(run_id))
        except NotFoundError:
            # Deleted with its chat since the stream named it.
            continue
    return any(
        run.id in working
        or run.status in WORKING_STATUSES
        or (run.finished_at is not None and run.finished_at >= now - _JUST_ENDED_S)
        for run in records
    )


async def _lacking(
    store: Store,
    thread_id: str,
    events: list[EventRecord],
    cursors: Mapping[str, int],
    family: set[str],
    working: set[str],
) -> list[EventRecord]:
    """Those of ``events``, read a little behind the ``cursors`` a phone connects with, that it may lack (item 4225):
    all above a run's cursor, and of the older ones those that may have been told after the cursor's own event
    (:data:`_TOLD_LATE_S`, :func:`_going_or_just_ended`). A run it named no cursor for comes whole."""
    now: float = time.time()
    at_cursor: dict[str, float] = {event.run_id: event.ts for event in events if cursors.get(event.run_id) == event.id}

    def above(event: EventRecord) -> bool:
        return event.id > cursors.get(event.run_id, 0)

    def told_late(event: EventRecord) -> bool:
        return event.ts >= min(now, at_cursor.get(event.run_id, now)) - _TOLD_LATE_S

    older: list[EventRecord] = [event for event in events if not above(event) and event.id != cursors[event.run_id]]
    going: bool = not all(told_late(event) for event in older) and await _going_or_just_ended(
        store, thread_id, family, working, now
    )
    late: set[int] = {event.id for event in older if going or told_late(event)}
    return [event for event in events if above(event) or event.id in late]


async def _unsent(store: Store, runs: set[str], sent: SentEvents) -> list[EventRecord]:
    return [event for event in await stored_events(store, runs, 0, sent.newest) if event.id not in sent]


def _frames(events: list[EventRecord], sent: SentEvents) -> bytes:
    for event in events:
        sent.add(event)
        _delta_sent(event)
    return b"".join(encode_event(event) for event in events)


async def _stored_frames(store: Store, runs: set[str], sent: SentEvents) -> bytes:
    return _frames(await _unsent(store, runs, sent), sent)


async def _change_now(store: Store, thread_id: str) -> tuple[bytes, bool]:
    """The revision as it stands, and whether the chat was deleted."""
    try:
        change: ThreadChanged = ThreadChanged(
            thread_id=thread_id, revision=await store.thread_revision(thread_id), deleted=False
        )
    except NotFoundError:
        change = ThreadChanged(thread_id=thread_id, revision=await store.newest_thread_revision(), deleted=True)
    return _marker(THREAD_CHANGED_EVENT, change.model_dump()), change.deleted


@dataclass(frozen=True)
class _HeldDelta:
    """Words being written (id 0), held up to :data:`DELTA_BATCH_S` from ``since`` so tokens go out together."""

    event: EventRecord
    since: float


def _held_prefix(held: _HeldDelta | None) -> bytes:
    """The frame of ``held`` when another frame flushes it, or empty bytes when nothing is held. A flushed delta is
    the first one of its run sent on the stream when none went before (item 3257)."""
    if held is None:
        return b""
    _delta_sent(held.event)
    return encode_event(held.event)


def _next_wait(
    now: float,
    *,
    written: float,
    owed: bool,
    heartbeat_s: float,
    held: _HeldDelta | None,
) -> float | None:
    """Seconds until the next flush, keepalive or held-delta deadline, or ``None`` when ``held`` is already due."""
    if held is not None:
        due: float = DELTA_BATCH_S - (now - held.since)
        return None if due <= 0 else due
    return (FLUSH_S if owed else heartbeat_s) - (now - written)


def _idle_frame(held: _HeldDelta | None) -> tuple[bytes, bool]:
    """The frame sent when a wait expires (the held delta, else a keepalive) and whether a flush keepalive is owed."""
    if held is None:
        return KEEPALIVE, False
    return _held_prefix(held), True


async def _quiet_frame(
    held: _HeldDelta | None, due: bool, fill: HistoryFill | None
) -> tuple[bytes, _HeldDelta | None, bool]:
    """What goes out when nothing new came, the delta still held and whether a flush keepalive is owed: a page of the
    history ``fill`` owes unless the held delta is ``due``, else :func:`_idle_frame`."""
    if fill is not None and fill.owes and not due:
        return await fill.page(), held, True
    frame, owed = _idle_frame(held)
    return frame, None, owed


def _thread_changed_frame(held: _HeldDelta | None, incoming: EventRecord) -> tuple[bytes, bool]:
    """Flush any held delta before a ``thread_changed`` event, and say whether the chat was deleted."""
    change: ThreadChanged = ThreadChanged.model_validate(incoming.data)
    return _held_prefix(held) + encode_event(incoming), change.deleted


def _live_frame(held: _HeldDelta | None, incoming: EventRecord, now: float) -> tuple[bytes | None, _HeldDelta | None]:
    """Advance ``held`` with a followed run's ``incoming`` event at ``now``, returning ``(frame, next_held)``."""
    if held is not None:
        joined: EventRecord | None = merged_delta(held.event, incoming)
        if joined is not None:
            return None, _HeldDelta(joined, held.since)
    if incoming.id <= 0 and incoming.kind == DELTA_EVENT:
        frame: bytes | None = None if held is None else _held_prefix(held)
        return frame, _HeldDelta(incoming, now)
    return _held_prefix(held) + encode_event(incoming), None


async def _opening_frames(
    ctx: ServerContext,
    thread_id: str,
    cursors: Mapping[str, int],
    family: set[str],
    sent: SentEvents,
    fill: HistoryFill | None,
) -> tuple[bytes, bool]:
    """The initial stored replay plus ``synchronized`` (or ``thread_changed`` if deleted), and ``deleted``. With
    ``fill`` the replay is each run's newest events, and the rest is owed."""
    store: Store = ctx.runtime.store
    family.update(await _members(ctx, thread_id, cursors))
    working: set[str] = {*ctx.manager.active_run_ids(), *ctx.manager.elsewhere_run_ids()}
    unsent: list[EventRecord] = await (_unsent(store, family, sent) if fill is None else fill.newest(family, cursors))
    lacking: list[EventRecord] = await _lacking(store, thread_id, unsent, cursors, family, working)
    frames: bytes = (b"" if fill is None else fill.opening()) + _frames(lacking, sent)
    try:
        revision: int = await store.thread_revision(thread_id)
    except NotFoundError:
        gone, _ = await _change_now(store, thread_id)
        return frames + gone, True
    synced: Synchronized = Synchronized(revision=revision, runs=dict(sent.newest))
    return frames + _marker(SYNCHRONIZED_EVENT, synced.model_dump()), False


async def _drop_frames(
    ctx: ServerContext,
    thread_id: str,
    family: set[str],
    sent: SentEvents,
    opened: float,
    held: _HeldDelta | None,
    signs: WordSigns | None,
) -> tuple[bytes, bool]:
    """Catch up after the bus queue dropped events, flushing ``held`` first, and say whether the chat was deleted."""
    store: Store = ctx.runtime.store
    await _recover_members(ctx, thread_id, family, opened)
    told, deleted = await _change_now(store, thread_id)
    caught: bytes = await _stored_frames(store, family, sent)
    if signs is not None:
        signs.forget()
    return _held_prefix(held) + caught + told, deleted


async def _incoming_frame(
    store: Store,
    thread_id: str,
    family: set[str],
    sent: SentEvents,
    held: _HeldDelta | None,
    incoming: EventRecord,
    signs: WordSigns | None,
) -> tuple[bytes | None, _HeldDelta | None, bool]:
    """Handle one event from the bus subscription, returning ``(frame, next_held, deleted)``."""
    if incoming.kind == THREAD_CHANGED_EVENT:
        frame, deleted = _thread_changed_frame(held, incoming)
        return frame, None, deleted
    if incoming.run_id not in family:
        if not await _legacy_join(store, thread_id, family, incoming):
            return None, held, False
        # Some persisted events may have followed this start before its chat could be verified.
        return _held_prefix(held) + await _stored_frames(store, {incoming.run_id}, sent), None, False
    # Asked before what was sent already is passed over: an event the opening sent takes the words back all the same.
    if (signs is not None and not signs.sends(incoming)) or incoming.id in sent:
        return None, held, False
    if incoming.id > 0:
        sent.add(incoming)
    next_frame, next_held = _live_frame(held, incoming, time.monotonic())
    return next_frame, next_held, False


async def _heard_frames(
    store: Store,
    thread_id: str,
    family: set[str],
    sent: SentEvents,
    held: _HeldDelta | None,
    heard: list[EventRecord],
    signs: WordSigns | None,
) -> tuple[bytes, _HeldDelta | None, bool]:
    """:func:`_incoming_frame` for each of ``heard``, the frames in one piece, up to a deletion of the chat."""
    pieces: list[bytes] = []
    for event in heard:
        frame, held, deleted = await _incoming_frame(store, thread_id, family, sent, held, event, signs)
        pieces.append(frame or b"")
        if deleted:
            return b"".join(pieces), held, True
    return b"".join(pieces), held, False


async def follow_thread(
    ctx: ServerContext,
    thread_id: str,
    cursors: Mapping[str, int],
    signs: WordSigns | None,
    fill: HistoryFill | None,
    *,
    heartbeat_s: float = HEARTBEAT_S,
) -> AsyncIterator[bytes]:
    """The chat's stream (module docstring): each run of ``cursors`` from its own cursor (its newest event id the
    client holds), the runs at work from their start, then live events, those of a run of a ``dotx`` command as the
    daemon relays them; of the words being written, those ``signs`` sends, all of them when it is ``None``. The opening
    sends a named run's events at or below its cursor only when one may have been told late (:func:`_lacking`, item
    4225), so a caught-up phone is sent little again. With ``fill`` a long run's older events go out after the opening,
    while nothing new waits (item 4445). A run that starts in the chat, or that a followed run starts, joins before its
    next event.
    The stored events are read again a little behind each run's newest one sent after the bus dropped events (as
    :func:`follow_run` does), so an event may come twice: a client keeps one per id. Ends when the chat is deleted or
    the daemon stops."""
    store: Store = ctx.runtime.store
    opened: float = time.time()
    family: set[str] = set(cursors)
    sent: SentEvents = SentEvents()
    sent.newest.update(cursors)
    async with (
        ctx.runtime.bus.subscribe_thread(thread_id, family) as feed,
        EventReader(feed.queue, ctx.stopping) as reader,
    ):
        opening, deleted = await _opening_frames(ctx, thread_id, cursors, family, sent, fill)
        yield opening
        if deleted:
            return
        dropped: int = 0
        owed: bool = False
        written: float = time.monotonic()
        # Words being written, held only up to DELTA_BATCH_S so the phone hears tokens a few at a time (item 1926).
        held: _HeldDelta | None = None
        while not ctx.stopping.is_set():
            wait_s: float | None = _next_wait(
                time.monotonic(),
                written=written,
                owed=owed,
                heartbeat_s=heartbeat_s,
                held=held,
            )
            # Even a perpetually busy queue cannot postpone a held batch beyond its deadline.
            quiet_s: float | None = 0.0 if wait_s is not None and fill is not None and fill.owes else wait_s
            incoming: EventRecord | None = None if quiet_s is None else await reader.next_event(quiet_s)
            if incoming is None:
                if ctx.stopping.is_set():
                    return
                quiet, held, owed = await _quiet_frame(held, wait_s is None, fill)
                written = time.monotonic()
                yield quiet
                continue
            if feed.dropped != dropped:
                dropped = feed.dropped
                caught_up, deleted = await _drop_frames(ctx, thread_id, family, sent, opened, held, signs)
                held = None
                owed, written = True, time.monotonic()
                yield caught_up
                if deleted:
                    return
            heard: list[EventRecord] = feed.without_holes(incoming)
            frame, held, ended = await _heard_frames(store, thread_id, family, sent, held, heard, signs)
            if frame:
                owed, written = True, time.monotonic()
                yield frame
            if ended:
                return


def merged_delta(held: EventRecord, incoming: EventRecord) -> EventRecord | None:
    """``held`` with ``incoming``'s words after its own, when both are words being written (id 0) of the same run's same
    step, of the same kind (thinking or text) and said as the same thing; ``None`` when they cannot be one frame."""
    if incoming.kind != DELTA_EVENT or incoming.id != 0 or held.id != 0 or incoming.run_id != held.run_id:
        return None
    if any(held.data.get(field) != incoming.data.get(field) for field in ("kind", "step", "says")):
        return None
    before: JsonValue = held.data.get("text")
    after: JsonValue = incoming.data.get("text")
    if not isinstance(before, str) or not isinstance(after, str):
        return None
    return held.model_copy(update={"data": {**held.data, "text": before + after}, "ts": incoming.ts})


@asynccontextmanager
async def _phone_notices(phone: tuple[PhoneLink, str] | None, feed: Subscription) -> AsyncIterator[None]:
    def notice() -> None:
        # Empty and not published on the bus: only the phone assigned the ask hears this notice.
        feed.offer(EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=time.time(), kind=PHONE_ASK_READY_EVENT, data={}))

    with nullcontext() if phone is None else phone[0].listen(phone[1], notice):
        yield


async def follow_threads(
    bus: EventBus,
    store: Store,
    stopping: asyncio.Event,
    *,
    heartbeat_s: float = HEARTBEAT_S,
    phone: tuple[PhoneLink, str] | None = None,
) -> AsyncIterator[bytes]:
    """Lifecycle and chat revisions, after a ``synchronized`` with the newest revision once the stream hears every
    change: a list read before it at an older one is read again (item 3709). A negotiated phone also hears its own empty
    ask notices."""
    async with (
        bus.subscribe_kinds(frozenset({*LIFECYCLE_KINDS, THREAD_CHANGED_EVENT})) as feed,
        EventReader(feed.queue, stopping) as reader,
        _phone_notices(phone, feed),
    ):
        opened: Synchronized = Synchronized(revision=await store.newest_thread_revision(), runs={})
        yield _marker(SYNCHRONIZED_EVENT, opened.model_dump())
        dropped: int = 0
        owed: bool = False
        while True:
            event: EventRecord | None = await reader.next_event(FLUSH_S if owed else heartbeat_s)
            if feed.dropped != dropped:
                dropped = feed.dropped
                yield RESYNC
            if event is None:
                if stopping.is_set():
                    return
                owed = False
                yield KEEPALIVE
            else:
                owed = True
                yield encode_event(event)


def parse_cursors(text: str) -> dict[str, int]:
    """``run_a:120,run_b:98`` as ``{"run_a": 120, "run_b": 98}``; ``InvalidValueError`` for any other form."""
    cursors: dict[str, int] = {}
    for part in (piece.strip() for piece in text.split(",")):
        if not part:
            continue
        run_id, colon, at = part.partition(":")
        if not colon or not run_id or not at.isascii() or not at.isdigit() or len(at) > 18:
            raise InvalidValueError(
                "cursors take run_id:event_id pairs, separated by commas", {"cursors": json.dumps(text[:200])}
            )
        cursors[run_id] = int(at)
    return cursors
