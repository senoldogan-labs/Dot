"""Standing orders (item 2846, finding F4 of issue 1959): everything the owner told Dot to do later or when something
happens, as one read-only list. A schedule (a loop, the morning brief and the evening check-in among them, and one that
a check or watched sources guard) and a watcher are each a row with the same few words: what it is, what sets it
off, what it does, when it last fired and fires next, and whether it is on, paused or failing.

Nothing here reads a store, a file or a clock, and nothing here changes a thing: the rows are built from records the
caller read."""

from collections.abc import Sequence
from typing import Literal

from dotagent.core.types import FrozenModel
from dotagent.proactive.watchers import WatcherRecord
from dotagent.scheduler.loops import is_loop
from dotagent.scheduler.plans import schedule_order
from dotagent.scheduler.watch import WATCH_GITHUB, WATCH_MAIL
from dotagent.store.models import AgentRecord, ScheduleRecord

type OrderKind = Literal["schedule", "loop", "brief", "checkin", "watcher"]
type OrderTrigger = Literal["time", "mail", "calendar", "github", "check", "web_change"]
type OrderAction = Literal["tell", "run"]
type OrderState = Literal["on", "paused", "failing"]

# Where a kind stands in the list: the two the owner switches on a card first, then the rest as they are made.
_KIND_ORDER: tuple[OrderKind, ...] = ("brief", "checkin", "schedule", "loop", "watcher")
_NOTE_CHARS: int = 160


class StandingOrder(FrozenModel):
    """A standing order as its row shows it. ``id`` is the id of the record in its own list (a schedule's or a
    watcher's), which the editor of its ``kind`` opens. ``trigger`` is what sets it off: ``time`` for a schedule, what a
    guard looks at for one that has a guard (``mail``, ``github``, ``web_change`` for a page, ``check`` for the owner's
    script). ``cron`` and ``run_at`` say when a schedule fires, ``minutes`` how often a mail,
    GitHub or check watcher looks and how long before an event a calendar one tells. ``action`` is ``tell`` (the owner
    is told) or ``run`` (a task starts); ``bot`` the name of the bot the task runs as, ``None`` for Dot. ``note`` says
    why it is failing or paused when its record does."""

    id: str
    kind: OrderKind
    name: str
    trigger: OrderTrigger
    cron: str | None
    run_at: float | None
    minutes: int | None
    action: OrderAction
    bot: str | None
    state: OrderState
    last_at: float | None
    next_at: float | None
    note: str


def _guard_trigger(record: ScheduleRecord) -> OrderTrigger:
    """What a schedule's guard looks at, or ``time`` for a schedule with none: the owner's check, or its watched
    sources (``mail``, ``github``, else a page)."""
    if record.options.precheck is not None:
        return "check"
    sources: tuple[str, ...] = record.options.watch
    if not sources:
        return "time"
    if any(source not in (WATCH_MAIL, WATCH_GITHUB) for source in sources):
        return "web_change"
    return "mail" if WATCH_MAIL in sources else "github"


def _kind_of(record: ScheduleRecord, brief_id: str | None, checkin_id: str | None) -> OrderKind:
    if record.id == brief_id:
        return "brief"
    if record.id == checkin_id:
        return "checkin"
    return "loop" if is_loop(record) else "schedule"


def _schedule_order(
    record: ScheduleRecord, agents: dict[str, AgentRecord], brief_id: str | None, checkin_id: str | None
) -> StandingOrder:
    kind: OrderKind = _kind_of(record, brief_id, checkin_id)
    agent: AgentRecord | None = None if record.options.agent_id is None else agents.get(record.options.agent_id)
    failing: bool = record.runs_failed_in_row > 0 or record.last_status.startswith("failed")
    state: OrderState = "on"
    note: str = ""
    if not record.enabled:
        state = "paused"
    elif agent is not None and agent.paused_at is not None:
        state, note = "paused", "the bot it runs as is paused"
    elif failing:
        state = "failing"
    if failing or (state == "paused" and note == ""):
        note = record.last_status if record.last_status != "done" else note
    return StandingOrder(
        id=record.id,
        kind=kind,
        name=record.name,
        trigger=_guard_trigger(record),
        cron=record.cron,
        run_at=record.run_at,
        minutes=None,
        # The brief and the check-in are written and told, never an errand.
        action="tell" if kind in ("brief", "checkin") else "run",
        bot=None if agent is None else agent.name,
        state=state,
        last_at=record.last_run_at,
        next_at=record.next_run_at if state == "on" else None,
        note=note[:_NOTE_CHARS],
    )


def _watcher_order(record: WatcherRecord) -> StandingOrder:
    state: OrderState = "paused" if not record.enabled else "failing" if record.state.error is not None else "on"
    return StandingOrder(
        id=record.id,
        kind="watcher",
        name=record.name,
        trigger=record.kind,
        cron=None,
        run_at=None,
        minutes=record.minutes,
        action=record.action,
        bot=None,
        state=state,
        last_at=record.state.looked_at,
        next_at=record.state.next_look_at if record.enabled else None,
        note=(record.state.error or "")[:_NOTE_CHARS],
    )


def standing_orders(
    schedules: Sequence[ScheduleRecord],
    agents: Sequence[AgentRecord],
    brief_id: str | None,
    checkin_id: str | None,
    watchers: Sequence[WatcherRecord],
) -> tuple[StandingOrder, ...]:
    """Every standing order: the brief, the check-in, the schedules (soonest first, switched-on ones first), the loops,
    then the watchers in the order they were made."""
    by_agent: dict[str, AgentRecord] = {agent.id: agent for agent in agents}
    rows: list[StandingOrder] = [
        *(_schedule_order(record, by_agent, brief_id, checkin_id) for record in sorted(schedules, key=schedule_order)),
        *(_watcher_order(record) for record in watchers),
    ]
    return tuple(sorted(rows, key=lambda row: _KIND_ORDER.index(row.kind)))
