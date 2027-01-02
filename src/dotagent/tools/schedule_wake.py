"""``schedule_create`` with ``on`` (item 4491): a run waits for what will arrive instead of looking for it on a clock.
What it sets is a watcher (:mod:`dotagent.proactive.watchers`) with a ``wake``: its first item that fits starts one run
in the chat that set it (:mod:`dotagent.proactive.watching`), and the watcher is gone. ``schedule_list`` and
``schedule_delete`` show and end these waits; a watcher the owner made is theirs, which no tool touches."""

import asyncio
import time
from typing import Literal
from zoneinfo import ZoneInfo

from dotagent.agent.bounds import agent_tools
from dotagent.config import WatchersConfig
from dotagent.core.errors import ToolInputError
from dotagent.oauth.tokens import Account
from dotagent.policy.types import ActionInfo
from dotagent.proactive.github import GITHUB_TOKEN_NAME
from dotagent.proactive.watchers import (
    DEFAULT_MINUTES,
    WAKE_S,
    WatcherRecord,
    WatcherRequest,
    WatcherWake,
    add_watcher,
    get_watcher,
    list_watchers,
    remove_watcher,
)
from dotagent.scheduler import DAEMON_NOTE
from dotagent.scheduler.timing import format_local
from dotagent.scheduler.told import tell_schedules_changed
from dotagent.secrets import optional_secret
from dotagent.store.models import ScheduleOptions
from dotagent.tools.base import ToolResult, ok
from dotagent.tools.context import ToolContext

# What a wait can be on: the kinds of watcher a run may set (a check is the owner's own).
WakeKind = Literal["mail", "github", "calendar"]
# The tool an agent must have to be handed what a wait on the kind brings in: a wait shows it the item itself.
_READS: dict[str, str] = {"mail": "mail_read", "calendar": "calendar_events"}
_ID_PREFIX: str = "wch_"
_GOAL_CHARS: int = 300
_SUMMARY_CHARS: int = 600


def is_wait_id(given: str) -> bool:
    """Whether ``given`` is a watcher's id rather than a schedule's."""
    return given.startswith(_ID_PREFIX)


def wait_action(name: str, goal: str, on: WakeKind, words: str) -> ActionInfo:
    """The step of setting a wait: it starts a run by itself later (``persistence``), and its summary holds the goal,
    which the review reads."""
    summary: str = f'Wait for {on} ("{words}") once, then run "{name}": {" ".join(goal.split())}'
    return ActionInfo(
        tool="schedule_create",
        kind="schedule",
        risk="medium",
        summary=summary if len(summary) <= _SUMMARY_CHARS else f"{summary[: _SUMMARY_CHARS - 1]}…",
        target="schedules",
        flags=("persistence",),
    )


def render_wait(record: WatcherRecord, wake: WatcherWake, zone: ZoneInfo, thread_id: str) -> str:
    """Two lines: what the wait is on, whose chat it wakes and when it gives up, then what it will do."""
    of: str = f" of {record.account}" if record.account else ""
    chat: str = "this chat" if wake.thread_id == thread_id else "another chat"
    off: str = "" if record.enabled else " · switched off"
    failing: str = f" · last look failed: {record.state.error}" if record.state.error else ""
    goal: str = " ".join(record.goal.split())
    return (
        f'- {record.id} "{record.name}" · waits for {record.kind}{of} matching "{record.words}", wakes {chat} once, '
        f"gives up {format_local(wake.until, zone)}{off}{failing}\n  goal: "
        f"{goal if len(goal) <= _GOAL_CHARS else goal[: _GOAL_CHARS - 1] + '…'}"
    )


async def waits(ctx: ToolContext) -> list[tuple[WatcherRecord, WatcherWake]]:
    """The waits runs set, in the order they were set."""
    return [(record, record.wake) for record in await list_watchers(ctx.runtime.store) if record.wake is not None]


async def _account(ctx: ToolContext, asked: str | None) -> str:
    """The address of the account a wait looks in: the one named, else the only one signed in."""
    if asked is not None:
        return (await ctx.runtime.accounts.account_of(asked)).address
    signed: list[Account] = await ctx.runtime.accounts.accounts()
    if len(signed) == 1:
        return signed[0].address
    if not signed:
        raise ToolInputError("no account is signed in: the user signs one in on Settings › Connect apps", {})
    raise ToolInputError(f"give account, one of: {', '.join(account.address for account in signed)}", {})


async def _refuse_what_cannot_wake(ctx: ToolContext, on: WakeKind, agent_id: str | None) -> None:
    """Refuse a wait that would never wake its chat, or hand an agent what its tools do not let it read."""
    config: WatchersConfig = ctx.runtime.config.watchers
    if not config.enabled or config.runs_per_hour == 0:
        raise ToolInputError(
            "watchers may not start runs on this Mac ([watchers] enabled, runs_per_hour), so nothing would wake this "
            "chat: schedule a look with cron instead",
            {},
        )
    allowed: frozenset[str] | None = await agent_tools(ctx.runtime.store, agent_id)
    needed: str | None = _READS.get(on)
    if needed is not None and allowed is not None and needed not in allowed:
        raise ToolInputError(f"this agent may not read {on}: its tools do not include {needed}", {"agent_id": agent_id})
    if on == "github" and await asyncio.to_thread(optional_secret, GITHUB_TOKEN_NAME) is None:
        raise ToolInputError("GitHub is not set up: the user adds its token on Settings › Connect apps", {})


async def make_wait(
    ctx: ToolContext,
    thread_id: str,
    options: ScheduleOptions,
    mode: Literal["task", "research"],
    *,
    name: str,
    goal: str,
    on: WakeKind,
    words: str,
    account: str | None,
    from_outside: bool,
) -> ToolResult:
    """Set the wait: a watcher whose run goes on in the chat ``thread_id``, started as ``options`` say, which hold the
    owner's choices and the owner's words the run holds (``made_by_run``). ``goal`` is the run's wording, as a
    schedule's is (item 2611)."""
    await _refuse_what_cannot_wake(ctx, on, options.agent_id)
    address: str = "" if on == "github" else await _account(ctx, account)
    wanted: str = words.strip()
    same: WatcherRecord | None = next(
        (
            record
            for record, wake in await waits(ctx)
            if (wake.thread_id, record.kind, record.account.casefold(), record.words.casefold())
            == (thread_id, on, address.casefold(), wanted.casefold())
        ),
        None,
    )
    if same is not None:
        raise ToolInputError(f"this chat already waits for that: {same.id} (schedule_delete ends it)", {})
    now: float = time.time()
    wake: WatcherWake = WatcherWake(
        thread_id=thread_id,
        until=now + WAKE_S,
        mode=mode,
        model=options.model,
        effort=options.effort,
        speed=options.speed,
        approvals=options.approvals,
        goal_mode=options.goal_mode,
        agent_id=options.agent_id,
        made_by_run=options.made_by_run,
        from_outside=from_outside,
    )
    request: WatcherRequest = WatcherRequest(
        name=name,
        kind=on,
        account=address,
        words=wanted,
        minutes=DEFAULT_MINUTES[on],
        action="run",
        goal=goal,
    )
    record: WatcherRecord = await add_watcher(ctx.runtime.store, request, now, wake)
    await tell_schedules_changed(ctx.runtime.bus)
    shown: str = render_wait(record, wake, ctx.runtime.schedule_zone, thread_id)
    return ok(
        f"Waiting:\n{shown}\nWhen it comes, this chat goes on with that goal, once: end your turn, and set no "
        f"schedule that looks for it. {DAEMON_NOTE}"
    )


async def delete_wait(ctx: ToolContext, watcher_id: str, thread_id: str) -> ToolResult:
    """End a wait a run set. A watcher the owner made is refused."""
    record: WatcherRecord = await get_watcher(ctx.runtime.store, watcher_id)
    wake: WatcherWake | None = record.wake
    if wake is None:
        raise ToolInputError(
            "that watcher is one the user made: they change or delete it under Watchers", {"watcher_id": watcher_id}
        )
    await remove_watcher(ctx.runtime.store, watcher_id)
    await tell_schedules_changed(ctx.runtime.bus)
    return ok(f"Deleted:\n{render_wait(record, wake, ctx.runtime.schedule_zone, thread_id)}")
