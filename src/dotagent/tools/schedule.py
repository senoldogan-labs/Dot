"""Schedule tools: run a goal later, or on a cron expression, without anyone being there.

A schedule is configuration that starts runs by itself, so creating and deleting one carries the ``persistence``
flag: the policy asks for approval once the run has read untrusted content. A run changes a schedule's time, switch,
watched sources and check in place (item 4384), never its chat or approvals. What an unattended run is told is written
in the chat it goes on in: by ``schedule_create``, or by ``schedule_change``, held as making one is (item 4443).
"""

import asyncio
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, Field, model_validator

from dotagent.agent.bounds import agent_runs_commands
from dotagent.agent.owner_words import typed_words, without_repeats
from dotagent.config import SchedulerConfig, ShellConfig
from dotagent.core.errors import InvalidValueError, ToolInputError
from dotagent.core.text import redact_known
from dotagent.core.types import JsonObject
from dotagent.policy.paths import expand_path
from dotagent.policy.types import APPROVALS_STRICTEST_FIRST, ActionInfo, ApprovalMode, Flag, Risk
from dotagent.proactive import BRIEF_KEY, CHECKIN_KEY
from dotagent.scheduler import DAEMON_NOTE
from dotagent.scheduler.command import command_goal
from dotagent.scheduler.plans import (
    CHECK_BESIDE_WATCH,
    COMMAND_TAKES_NO_CHECK,
    ScheduleRequest,
    create_schedule,
    disable_schedule,
    edit_schedule,
    enable_schedule,
    pause_schedule,
    remove_schedule,
    render_schedule,
    render_schedule_entry,
    render_schedule_header,
    schedule_order,
    schedule_revision,
    schedule_timing,
    schedule_zone,
)
from dotagent.scheduler.precheck import check_name, ready_check
from dotagent.scheduler.timing import Timing, describe_timing, format_local, local_moment, next_firing, plan_timing
from dotagent.scheduler.told import tell_schedules_changed
from dotagent.scheduler.watch import MOST_SOURCES, watch_sources
from dotagent.secrets import known_secrets
from dotagent.server import CLI_SOURCE
from dotagent.store.db import Store
from dotagent.store.models import (
    SPOKEN_EVENT,
    ChatChoices,
    ChatMode,
    OwnerWord,
    RunMade,
    RunMode,
    RunRecord,
    ScheduleCommand,
    ScheduleOptions,
    ScheduleRecord,
)
from dotagent.tools.base import (
    ACTING_MODES,
    ALL_MODES,
    RegisteredTool,
    ToolArgs,
    ToolResult,
    make_live_tool,
    make_tool,
    mark_untrusted,
    ok,
)
from dotagent.tools.context import ToolContext, read_outside
from dotagent.tools.shell import ShellArgs, classify_shell, refuse_long_line

_TIMEOUT_S: float = 30.0
_SUMMARY_CHARS: int = 600


def _clip(text: str, limit: int) -> str:
    flat: str = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"


def _action(tool: str, summary: str, risk: Risk) -> ActionInfo:
    return ActionInfo(
        tool=tool,
        kind="schedule",
        risk=risk,
        summary=_clip(summary, _SUMMARY_CHARS),
        target="schedules",
        flags=("persistence",),
    )


# What a schedule's watched sources do (item 2138), for the model that makes or changes one (item 2361).
_WATCH_WORDS: str = (
    "Checked with no model before each firing: 'mail', 'github' or an http(s) address; unchanged, the firing does "
    "nothing. Cron only."
)

# What a schedule's check is (item 1855), for the model that makes or changes one (item 2657).
_CHECK_WORDS: str = (
    "A check in Dot's checks folder, run first with no model: the run starts only when it says wake. "
    "Cron only; not with watch."
)


def _plain_check(name: str) -> str:
    """``name`` as the checks folder names a check (:func:`dotagent.scheduler.precheck.check_name`), refused here as
    the arguments of a call, before the plan checks that the file is there and executable as the API's save does."""
    try:
        return check_name(name)
    except InvalidValueError as error:
        raise ValueError(error.message) from error


# The file name of a check in Dot's checks folder, held to what the checks folder accepts.
type CheckName = Annotated[str, AfterValidator(_plain_check)]


class CreateArgs(ToolArgs):
    name: str = Field(min_length=1, max_length=80)
    goal: str | None = Field(
        default=None,
        min_length=10,
        max_length=4000,
        description=(
            "The complete task for the future run: it goes on in this chat with its model, reasoning, speed, approvals "
            "and goal mode, nobody watching. With cron the same words run every time: no date or news of today; what "
            "changes goes in a file the run reads first and updates. Give goal or command."
        ),
    )
    command: str | None = Field(
        default=None,
        min_length=1,
        max_length=4000,
        description=(
            "Instead of a goal: a zsh command line for a script that does the whole job, run with no model, under "
            "shell's rules and sandbox. Daily automation goes here, never in launchd, cron or another scheduler "
            "outside Dot."
        ),
    )
    cwd: str | None = Field(default=None, description="With command: its folder.")
    timeout_s: int | None = Field(default=None, ge=1, description="With command: seconds before it is killed.")
    cron: str | None = Field(
        default=None,
        description=(
            "Recurring: five fields (minute hour day-of-month month day-of-week), local time, e.g. '0 9 * * 1-5'. At "
            "most every 5 minutes."
        ),
    )
    at: str | None = Field(
        default=None,
        description="One run: local date and time, e.g. '2026-10-06T09:30'. Give cron or at.",
    )
    mode: Literal["task", "research"] | None = Field(
        default=None,
        description="task may act on the Mac and the web; research only reads and reports. Default: this chat's.",
    )
    watch: list[str] = Field(
        default_factory=list,
        max_length=MOST_SOURCES,
        description=_WATCH_WORDS,
    )
    precheck: CheckName | None = Field(default=None, description=_CHECK_WORDS)

    @model_validator(mode="after")
    def _goal_or_command(self) -> Self:
        if (self.goal is None) == (self.command is None):
            raise ValueError("give goal for a model's run or command for a command, one of the two")
        if self.watch and (self.command is not None or self.cron is None):
            raise ValueError("watch goes with a goal and cron")
        if self.precheck is not None:
            if self.command is not None:
                raise ValueError(COMMAND_TAKES_NO_CHECK)
            if self.cron is None:
                raise ValueError("a check belongs to a repeating schedule: give cron, or leave the check out")
            if self.watch:
                raise ValueError(CHECK_BESIDE_WATCH)
        if self.command is None and (self.cwd is not None or self.timeout_s is not None):
            raise ValueError("cwd and timeout_s go with command")
        if self.command is not None and self.mode == "research":
            raise ValueError("a command schedule runs as a task: leave mode out")
        return self


def schedule_mode(asked: Literal["task", "research"] | None, chat: ChatMode | RunMode) -> Literal["task", "research"]:
    """The mode of a schedule a chat makes: the one asked, else the chat's own; a chat that only talks, and one on Auto
    (item 495), schedules tasks, which is what a schedule's run can be."""
    if asked is not None:
        return asked
    return "research" if chat == "research" else "task"


# The event of a schedule a run made, which the conversation shows as a line that leads to it (item 665).
SCHEDULE_MADE_EVENT: str = "schedule_made"


def chat_options(run: RunRecord, choices: ChatChoices | None, made_by_run: RunMade | None) -> ScheduleOptions:
    """How the runs of a schedule that the run ``run`` makes start (item 291): as the next follow-up of its chat starts,
    ``choices`` (those its first run started with, until the owner picked others), else as ``run`` started, its chat's
    runs being older than kept choices; and in that chat, as its agent (item 463), within that agent's bounds, or as
    Dot. They are the owner's choices, never the model's: the model names no agent. ``made_by_run`` says who wrote its
    goal (item 2611): ``None`` for the owner's (such as a loop), the owner's words of the run for a run's."""
    if choices is None:
        return ScheduleOptions(
            model=run.model,
            effort=run.effort,
            speed=run.speed,
            approvals=run.approvals,
            goal_mode=run.goal_mode,
            timezone=None,
            history_runs=None,
            same_chat=True,
            stop_after_failures=None,
            notify=None,
            agent_id=run.agent_id,
            made_by_run=made_by_run,
        )
    return ScheduleOptions(
        model=choices.model,
        effort=choices.effort,
        speed=choices.speed,
        approvals=choices.approvals,
        goal_mode=choices.goal_mode,
        timezone=None,
        history_runs=None,
        same_chat=True,
        stop_after_failures=None,
        notify=None,
        agent_id=run.agent_id,
        made_by_run=made_by_run,
    )


def tool_timing(cron: str | None, at: str | None, ctx: ToolContext) -> Timing:
    """When the ``cron`` or the ``at`` a tool was given fires, in the Mac's time zone, held to the scheduler's
    ``min_interval_s``."""
    return plan_timing(cron, at, ctx.runtime.schedule_zone, ctx.runtime.config.scheduler.min_interval_s, time.time())


def create_action(name: str, when: str, mode: str, goal: str) -> ActionInfo:
    """The step of making the schedule ``name``: its summary holds the whole goal, on the card and for the review, which
    reads it whole (item 1251): every firing runs all of it, not what fits the card (the review of 2026-11-01)."""
    summary: str = f'Schedule "{name}" ({when}, {mode}): {" ".join(goal.split())}'
    return _action("schedule_create", "", "medium").model_copy(update={"summary": summary})


# The risks of a step, least first.
_RISKS: tuple[Risk, ...] = ("safe", "low", "medium", "high")


def command_create_action(name: str, when: str, shell: ActionInfo) -> ActionInfo:
    """The step of making the command schedule ``name`` (item 2323), weighed as running its command now and at every
    firing is: the shell guard's step for the command (``shell``, :func:`dotagent.tools.shell.classify_shell`), its
    kind, flags and target, at least of medium risk and marked ``persistence``, since it starts runs by itself. Its
    tool is ``schedule_create``, so that a rule or a "don't ask again" given for the command alone does not cover it."""
    risk: Risk = shell.risk if _RISKS.index(shell.risk) >= _RISKS.index("medium") else "medium"
    flags: tuple[Flag, ...] = shell.flags if "persistence" in shell.flags else (*shell.flags, "persistence")
    return shell.model_copy(
        update={
            "tool": "schedule_create",
            "risk": risk,
            "flags": flags,
            "summary": _clip(f'Schedule "{name}" ({when}, no model): {shell.summary}', _SUMMARY_CHARS),
        }
    )


def goal_of(args: CreateArgs) -> str:
    """The goal of ``args`` that schedule a model's run; a call that gives a command has none."""
    if args.goal is None:
        raise ToolInputError("this schedule runs a command, not a goal", {"command": args.command})
    return args.goal


def schedule_command(args: CreateArgs, shell: ShellConfig) -> ScheduleCommand | None:
    """The command ``args`` schedule, its time limit the one given or the shell's default, held to the shell's most;
    ``None`` for a goal."""
    if args.command is None:
        return None
    asked: int = shell.default_timeout_s if args.timeout_s is None else args.timeout_s
    return ScheduleCommand(command=args.command, cwd=args.cwd, timeout_s=min(asked, shell.max_timeout_s))


def goal_create_action(args: CreateArgs, when: str) -> ActionInfo:
    """The step of making the goal schedule ``args`` at ``when``, noting its check or watched sources when set."""
    mode: str = "this chat's mode" if args.mode is None else args.mode
    made: ActionInfo = create_action(args.name, when, mode, goal_of(args))
    if args.precheck is not None:
        return made.model_copy(update={"summary": f"{made.summary} (runs only if its check says so: {args.precheck})"})
    if not args.watch:
        return made
    return made.model_copy(update={"summary": f"{made.summary} (runs only when changed: {', '.join(args.watch)})"})


async def _classify_create(args: CreateArgs, ctx: ToolContext) -> ActionInfo:
    when: str = describe_timing(tool_timing(args.cron, args.at, ctx), ctx.runtime.schedule_zone)
    if args.precheck is not None:
        # The API refuses a check that is not there when the schedule is saved (plans.py): the owner is asked
        # nothing for a schedule whose first firing could only fail.
        ready_check(args.precheck)
    if args.command is not None:
        refuse_long_line(args.command, ctx)
        # Beside the loop, as the shell tool judges its line (item 4211).
        shell: ActionInfo = await asyncio.to_thread(
            classify_shell,
            ShellArgs(command=args.command, cwd=args.cwd, timeout_s=None),
            ctx.workspace,
            ctx.runtime.protected,
            ctx.runtime.dot_paths,
        )
        return command_create_action(args.name, when, shell)
    return goal_create_action(args, when)


async def _check_command_schedule(command: ScheduleCommand, owner: RunRecord, ctx: ToolContext) -> None:
    """Refuse a command schedule when the owning agent cannot run commands or the command's folder is absent."""
    if not await agent_runs_commands(ctx.runtime.store, owner.agent_id):
        # Its firings would run as this agent, whose tools do not hold the shell (item 86).
        raise ToolInputError(
            "this agent may not run commands, so it cannot schedule one: its tools do not include shell",
            {"agent_id": owner.agent_id},
        )
    if command.cwd is not None:
        folder: Path = expand_path(command.cwd, ctx.workspace)
        if not await asyncio.to_thread(folder.is_dir):
            raise ToolInputError("the folder of the command does not exist", {"cwd": command.cwd})


def create_request(
    args: CreateArgs,
    owner: RunRecord,
    choices: ChatChoices | None,
    command: ScheduleCommand | None,
    made_by_run: RunMade,
    *,
    from_outside: bool,
) -> ScheduleRequest:
    """The schedule request a ``schedule_create`` call saves for ``owner``'s chat."""
    chat_mode: ChatMode | RunMode = owner.mode if choices is None else choices.mode
    return ScheduleRequest(
        name=args.name,
        goal=command_goal(command) if command is not None else goal_of(args),
        cron=args.cron,
        at=args.at,
        mode="task" if command is not None else schedule_mode(args.mode, chat_mode),
        # A run that read a page or a mail may be making its words a schedule: each firing then starts tainted
        # (the review of 2026-11-01), so what reaches other people or lasts asks first.
        # The goal is the run's wording, whatever a page it read put in it: its firings take the owner's words this
        # run holds, never the goal (item 2611).
        # Its check (item 2657) and its watched sources (item 2138) are as the run named them; plans.py holds both
        # to what it holds the API's to: a plain file name of an executable check in the checks folder, a repeating
        # schedule only, and never a check beside watched sources.
        options=chat_options(owner, choices, made_by_run).model_copy(
            update={
                "from_outside": from_outside,
                "command": command,
                "watch": watch_sources(args.watch),
                "precheck": args.precheck,
            }
        ),
    )


def schedule_made_event(record: ScheduleRecord, zone: ZoneInfo) -> JsonObject:
    """The ``schedule_made`` event payload for ``record`` as kept in ``zone`` (items 665 and 1178): its rhythm in words
    from the cron, which the page reads as the Scheduled tasks page does, else its one time (``run_at``, which the page
    says
    in its language; ``when`` is the daemon's words, for the events written before), both of the schedule as it was
    kept."""
    return {
        "schedule_id": record.id,
        "name": record.name,
        "cron": record.cron,
        "run_at": record.run_at,
        "when": schedule_timing(record, zone),
    }


def created_reply(record: ScheduleRecord, zone: ZoneInfo, *, is_command: bool) -> str:
    """The reply ``schedule_create`` hands back for the newly saved ``record``."""
    if is_command:
        return (
            f"Scheduled: {render_schedule(record, zone)}\nEach time runs the command with no model, in this chat, "
            "under its approvals; its exit code and output are kept as the task's answer."
        )
    return (
        f"Scheduled: {render_schedule(record, zone)}\nEach run goes on in this chat, with its model, reasoning "
        "level, speed, approvals and goal mode."
    )


async def _run_create(args: CreateArgs, ctx: ToolContext) -> ToolResult:
    zone: ZoneInfo = ctx.runtime.schedule_zone
    store: Store = ctx.runtime.store
    # A run cannot choose how unattended runs start (model, approvals, goal mode): they start as the owner's chat
    # does, in that chat (item 291); a helper's schedule is its parent's chat's.
    current: RunRecord = await store.get_run(ctx.run_id)
    owner: RunRecord = current if current.parent_run_id is None else await store.get_run(current.parent_run_id)
    choices: ChatChoices | None = await store.chat_choices(owner.thread_id)
    command: ScheduleCommand | None = schedule_command(args, ctx.runtime.config.shell)
    if command is not None:
        await _check_command_schedule(command, owner, ctx)
    # A run started by voice makes a schedule that asks as it does (item 2652): every firing's messages, posts,
    # releases and deletions wait for the owner's tap.
    spoken: bool = bool(await store.events_of_kind(ctx.run_id, SPOKEN_EVENT, 1))
    made_by_run: RunMade = RunMade(owner_words=ctx.gate.lasting(), spoken=spoken)
    request: ScheduleRequest = create_request(
        args, owner, choices, command, made_by_run, from_outside=await read_outside(ctx)
    )
    record: ScheduleRecord = await create_schedule(
        store, ctx.runtime.config.scheduler, zone, request, time.time(), owner.thread_id
    )
    await ctx.runtime.bus.emit(ctx.run_id, SCHEDULE_MADE_EVENT, schedule_made_event(record, zone), True)
    await tell_schedules_changed(ctx.runtime.bus)
    reply: str = created_reply(record, zone, is_command=command is not None)
    # Only a run of ``dotx run`` can be at work with no daemon beside it to start the schedule's.
    return ok(f"{reply} {DAEMON_NOTE}" if owner.source == CLI_SOURCE else reply)


def _create_tool() -> RegisteredTool:
    return make_live_tool(
        name="schedule_create",
        description=(
            "Run a goal later, once or repeatedly, unattended, when they ask for something at a time or "
            "rhythm, in the Mac's local time. A script that does the "
            "whole job takes command instead of goal, with no model. Look in schedule_list first: no duplicates."
        ),
        args_model=CreateArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=_TIMEOUT_S,
        classify=_classify_create,
        run=_run_create,
    )


class ListArgs(ToolArgs):
    """No arguments."""


def _list_tool() -> RegisteredTool:
    def classify(args: ListArgs, ctx: ToolContext) -> ActionInfo:
        return ActionInfo(
            tool="schedule_list", kind="meta", risk="safe", summary="List schedules", target="schedules", flags=()
        )

    async def run(args: ListArgs, ctx: ToolContext) -> ToolResult:
        zone: ZoneInfo = ctx.runtime.schedule_zone
        records: list[ScheduleRecord] = sorted(await ctx.runtime.store.list_schedules(), key=schedule_order)
        if not records:
            return ok("No schedules.")
        lines: list[str] = [render_schedule_header(len(records), zone)]
        lines.extend([render_schedule_entry(record, await schedule_zone(record.options, zone)) for record in records])
        # A schedule a run made after it read outside content may hold those words in its name and goal: the list
        # that shows them marks the reader as a page would (item 978, the security audit of 2026-11-05).
        outside: list[str] = [record.id for record in records if record.options.from_outside]
        if not outside:
            return ok("\n".join(lines))
        lines.append(
            f"The schedules {', '.join(outside)} were made by a run that read content third parties can author."
        )
        return mark_untrusted(ok("\n".join(lines)))

    return make_tool(
        name="schedule_list",
        description="List the schedules: what runs when, what is next and how the last run went.",
        args_model=ListArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=_TIMEOUT_S,
        classify=classify,
        run=run,
    )


class DeleteArgs(ToolArgs):
    schedule_id: str = Field(min_length=4, description="The id as shown by schedule_list, for example sch_1a2b3c4d5e.")


def _delete_tool() -> RegisteredTool:
    async def classify(args: DeleteArgs, ctx: ToolContext) -> ActionInfo:
        record: ScheduleRecord = await ctx.runtime.store.get_schedule(args.schedule_id)
        return _action("schedule_delete", f'Delete schedule "{record.name}" ({record.id})', "low")

    async def run(args: DeleteArgs, ctx: ToolContext) -> ToolResult:
        record: ScheduleRecord = await remove_schedule(ctx.runtime.store, args.schedule_id)
        await tell_schedules_changed(ctx.runtime.bus)
        own_zone: ZoneInfo = await schedule_zone(record.options, ctx.runtime.schedule_zone)
        return ok(f"Deleted: {render_schedule(record, own_zone)}")

    return make_live_tool(
        name="schedule_delete",
        description=(
            "Delete a schedule by its schedule_id, the id schedule_list shows, because it is no longer wanted."
        ),
        args_model=DeleteArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=_TIMEOUT_S,
        classify=classify,
        run=run,
    )


# The tool that changes a schedule in place (item 4384), and the one it grew from, under whose name a call that sets a
# watch or a check alone is still judged: a rule or a saved list for it covers that and nothing more.
SCHEDULE_CHANGE_TOOL: str = "schedule_change"
SCHEDULE_WATCH_GRANT: str = "schedule_watch"
SCHEDULE_GOAL_GRANT: str = "schedule_goal"
SCHEDULE_CREATE_TOOL: str = "schedule_create"
_FIRST_FIELDS: frozenset[str] = frozenset({"watch", "precheck"})
_SWITCH_ALONE: frozenset[str] = frozenset({"schedule_id", "enabled"})


class ChangeArgs(ToolArgs):
    # What is left out stays as the schedule has it.
    schedule_id: str = Field(min_length=4, description="The id as shown by schedule_list.")
    goal: str | None = Field(
        default=None,
        min_length=10,
        max_length=4000,
        description="What it does from now on, whole: it takes the place of the goal it has. Give revision too.",
    )
    revision: str | None = Field(
        default=None, description="With goal: the revision beside the goal you read (your standing work, or recall)."
    )
    enabled: bool | None = Field(default=None, description="false switches it off, true on again.")
    skip_until: str | None = Field(
        default=None,
        description="Repeating: paused until this local date and time ('not this week').",
    )
    cron: str | None = Field(default=None, description="A new rhythm, as schedule_create's.")
    at: str | None = Field(default=None, description="A new single time, as schedule_create's.")
    # What a repeating schedule runs first (items 2138 and 2657): the sources it watches or the check it runs.
    watch: list[str] | None = Field(
        default=None,
        max_length=MOST_SOURCES,
        description="As schedule_create's, alone in a call; an empty list removes them.",
    )
    precheck: CheckName | None = Field(
        default=None, description="As schedule_create's, alone in a call; null removes it."
    )

    @model_validator(mode="after")
    def _something_changes(self) -> Self:
        given: set[str] = {
            name for name in ("goal", "enabled", "skip_until", "cron", "at") if getattr(self, name) is not None
        } | (_FIRST_FIELDS & self.model_fields_set)
        if not given:
            raise ValueError("give what changes: goal, enabled, skip_until, cron, at, watch or precheck")
        if (self.goal is None) != (self.revision is None):
            raise ValueError("goal and revision go together: recall shows a schedule's goal with its revision")
        # Judged under a name of its own (:data:`SCHEDULE_WATCH_GRANT`), so that name covers all of such a call.
        if self.sets_first and given - _FIRST_FIELDS:
            raise ValueError("watch and precheck go in a call of their own")
        if self.cron is not None and self.at is not None:
            raise ValueError("give either cron or at, not both")
        if self.skip_until is not None and (self.enabled is False or self.at is not None):
            raise ValueError("skip_until is for a repeating schedule that stays on")
        if self.precheck is not None and self.watch:
            raise ValueError(CHECK_BESIDE_WATCH)
        return self

    @property
    def sets_first(self) -> bool:
        """Whether the call sets what the schedule runs first, which it then does alone."""
        return bool(_FIRST_FIELDS & self.model_fields_set)


def watch_edit(args: ChangeArgs, record: ScheduleRecord) -> tuple[tuple[str, ...], str | None]:
    """The watched sources and the check ``args`` sets on the repeating schedule ``record``: what the call names, and
    what it leaves as the schedule has it; an empty list removes the sources and ``null`` the check (item 2657)."""
    watch: tuple[str, ...] = (
        watch_sources(args.watch or []) if "watch" in args.model_fields_set else record.options.watch
    )
    precheck: str | None = args.precheck if "precheck" in args.model_fields_set else record.options.precheck
    return watch, precheck


def edited_plan(
    record: ScheduleRecord, watch: tuple[str, ...], precheck: str | None, from_outside: bool
) -> ScheduleRequest:
    """The plan of the repeating schedule ``record`` as it is, its watched sources ``watch`` and its check ``precheck``
    instead of its own (items 2361 and 2657); a one-time schedule has no firing to hold back and is refused. An edit
    from a chat that read a page marks it as a schedule made there is marked (item 4267), and no edit clears a mark
    that stands."""
    if record.cron is None:
        refused: str = (
            "a check belongs to a repeating schedule"
            if precheck is not None
            else "watched sources belong to a repeating schedule"
        )
        raise ToolInputError(refused, {"schedule_id": record.id})
    return ScheduleRequest(
        name=record.name,
        goal=record.goal,
        cron=record.cron,
        at=None,
        mode=record.mode,
        options=record.options.model_copy(
            update={"watch": watch, "precheck": precheck, "from_outside": record.options.from_outside or from_outside}
        ),
    )


def moved_plan(record: ScheduleRecord, args: ChangeArgs, zone: ZoneInfo) -> ScheduleRequest:
    """The plan of ``record`` at the time ``args`` gives, or at its own; its goal, chat, approvals and what it runs
    first stay. A time carries no words of a page, so it marks nothing, and no edit clears a mark (item 4267)."""
    timed: bool = args.cron is not None or args.at is not None
    own: datetime | None = None if record.run_at is None else datetime.fromtimestamp(record.run_at, tz=zone)
    return ScheduleRequest(
        name=record.name,
        goal=record.goal,
        cron=args.cron if timed else record.cron,
        at=args.at if timed or own is None else own.replace(tzinfo=None).isoformat(),
        mode="research" if record.mode == "research" else "task",
        options=record.options,
        written_over=schedule_revision(record),
    )


def rewritten_plan(
    plan: ScheduleRequest, goal: str, words: Sequence[OwnerWord], *, spoken: bool, from_outside: bool
) -> ScheduleRequest:
    """``plan`` with the ``goal`` a run of its chat wrote (item 4443). Its firings take the owner's words as their
    authority, those the schedule stood for before and the ``words`` this run holds, never the goal; and what the
    schedule was marked with, made by voice or from outside content, stays."""
    made: RunMade | None = plan.options.made_by_run
    before: tuple[OwnerWord, ...] = typed_words(plan.goal) if made is None else made.owner_words
    made_by_run: RunMade = RunMade(
        owner_words=without_repeats((*before, *words)), spoken=spoken or (made is not None and made.spoken)
    )
    return plan.model_copy(
        update={
            "goal": goal,
            "options": plan.options.model_copy(
                update={"made_by_run": made_by_run, "from_outside": plan.options.from_outside or from_outside}
            ),
        }
    )


def _skipped_to(record: ScheduleRecord, args: ChangeArgs, until: str, zone: ZoneInfo, now: float) -> float:
    """The first firing from the local time ``until`` on of the schedule ``record`` as ``args`` leave it."""
    cron: str | None = args.cron or record.cron
    if not record.enabled and args.enabled is not True:
        raise ToolInputError("this schedule is switched off: give enabled true beside skip_until", {"id": record.id})
    if cron is None:
        raise ToolInputError("skip_until belongs to a repeating schedule", {"schedule_id": record.id})
    moment: float = local_moment(until, zone, now)
    if moment <= now:
        raise ToolInputError("'skip_until' is not in the future", {"skip_until": until, "now": format_local(now, zone)})
    # A second before, as a firing at that very time is not skipped.
    following: float | None = next_firing(cron, moment - 1, zone)
    if following is None:
        raise ToolInputError("this schedule has no run after that time", {"skip_until": until, "cron": cron})
    return following


def _check_first(args: ChangeArgs, record: ScheduleRecord) -> None:
    """Refuse a check or watched sources ``record`` cannot have, before anyone is asked."""
    watch, precheck = watch_edit(args, record)
    if record.cron is None:
        raise ToolInputError(
            "a check or watched sources belong to a repeating schedule: a one-time schedule fires once, with "
            "nothing to hold it back",
            {"schedule_id": record.id},
        )
    if precheck is not None and watch:
        raise ToolInputError(CHECK_BESIDE_WATCH, {"check": precheck})
    if precheck is not None and record.options.command is not None:
        raise ToolInputError(COMMAND_TAKES_NO_CHECK, {"schedule_id": record.id})


def _first_words(args: ChangeArgs, record: ScheduleRecord) -> str:
    """What the schedule runs first from now on, as the owner reads it."""
    watch, precheck = watch_edit(args, record)
    named: str = f'"{record.name}" ({record.id})'
    if precheck is not None:
        return f"Run {named} only if its check {precheck} says to wake"
    return f"Watch {', '.join(watch)} before {named} runs" if watch else f"Run {named} every firing"


def _turns_on(args: ChangeArgs, record: ScheduleRecord) -> bool:
    """Whether the schedule is on once the call is done: as asked, else on when it is or has a new single time to run
    at, as one that ran is off."""
    return args.enabled if args.enabled is not None else record.enabled or args.at is not None


def _only_takes_away(args: ChangeArgs, record: ScheduleRecord, zone: ZoneInfo, now: float) -> bool:
    """Whether the call can only have the schedule run less: it is switched off, or one that is on waits for a later
    firing than it did."""
    if args.enabled is False:
        return args.goal is None and args.cron is None and args.at is None
    if args.skip_until is None or args.model_fields_set - {"schedule_id", "skip_until"}:
        return False
    waits_for: float | None = record.next_run_at if record.enabled else None
    return waits_for is not None and _skipped_to(record, args, args.skip_until, zone, now) >= waits_for


async def _refuse_looser(args: ChangeArgs, record: ScheduleRecord, zone: ZoneInfo, ctx: ToolContext) -> None:
    """Refuse a change of a schedule whose runs ask the owner less than this run does, unless it only takes away
    (:func:`_only_takes_away`): its work would get done unasked, or more often, by a run that asks first, as a note to
    such a run would have it (item 957). The mode is the one a firing starts with: the schedule's own, its agent's, the
    configured one. A run started by voice asks before it sends, posts, puts live or deletes in every mode (item 2652),
    so it moves or switches on no schedule but one made by voice, whose firings ask as it does; what one runs first it
    sets as it could before this tool."""
    if _only_takes_away(args, record, zone, time.time()):
        return
    made: RunMade | None = record.options.made_by_run
    held: bool = not args.sets_first and not (made is not None and made.spoken)
    if held and await ctx.runtime.store.events_of_kind(ctx.run_id, SPOKEN_EVENT, 1):
        raise ToolInputError(
            "this task was started by voice, which asks the user before a message, a post or a deletion, and the runs "
            "of this schedule do not: by voice it is not moved or switched on, and may be switched off or paused "
            "longer; the user writes any other change in the chat or makes it on their phone (Scheduled)",
            {"schedule_id": record.id},
        )
    # A new goal outlives free mode, so it is held to the run's own mode, as a schedule the run makes is.
    asks: ApprovalMode = "yolo" if ctx.runtime.approvals.free and args.goal is None else ctx.approvals
    theirs: ApprovalMode | None = record.options.approvals
    if theirs is None and record.options.agent_id is not None:
        theirs = (await ctx.runtime.store.get_agent(record.options.agent_id)).approvals
    theirs = theirs or ctx.runtime.config.policy.approvals
    if APPROVALS_STRICTEST_FIRST.index(theirs) > APPROVALS_STRICTEST_FIRST.index(asks):
        raise ToolInputError(
            f"the runs of this schedule work in {theirs}, which asks the user less than this run's {asks}: this run "
            "may switch it off or pause it longer; any other change the user makes on their phone (Scheduled), or asks "
            "for in a chat that works in the same mode",
            {"schedule_id": record.id, "approvals": theirs},
        )


def _change_words(args: ChangeArgs, record: ScheduleRecord, zone: ZoneInfo, ctx: ToolContext) -> str:
    """What the call does, in one line for the card; a time the schedule cannot keep is refused here."""
    now: float = time.time()
    parts: list[str] = []
    if args.enabled is not None or _turns_on(args, record) != record.enabled:
        parts.append("switch it on" if _turns_on(args, record) else "switch it off")
    if args.cron is not None or args.at is not None:
        timing: Timing = plan_timing(args.cron, args.at, zone, ctx.runtime.config.scheduler.min_interval_s, now)
        parts.append(f"run it at {describe_timing(timing, zone)}")
    if args.skip_until is not None:
        parts.append(f"no run before {format_local(_skipped_to(record, args, args.skip_until, zone, now), zone)}")
    if args.goal is not None:
        parts.append(f"from now on: {' '.join(args.goal.split())}")
    return f'Change schedule "{record.name}" ({record.id}): {"; ".join(parts)}'


async def _refuse_elsewhere(record: ScheduleRecord, ctx: ToolContext) -> None:
    """Refuse to rewrite ``record`` from a run of another chat than the one it goes on in; a helper's chat is that of
    the run it helps."""
    if record.thread_id is None:
        raise ToolInputError(
            "this schedule has no chat before its first run: the user rewrites it on the phone",
            {"schedule_id": record.id},
        )
    if record.thread_id == ctx.thread_id:
        return
    parent: str | None = (await ctx.runtime.store.get_run(ctx.run_id)).parent_run_id
    if parent is None or (await ctx.runtime.store.get_run(parent)).thread_id != record.thread_id:
        raise ToolInputError(
            "this schedule goes on in another chat, and what it does is rewritten there: here you may move it, "
            "switch it off or delete it, and make another with schedule_create",
            {"schedule_id": record.id, "chat": record.thread_id},
        )


async def _refuse_rewrite(args: ChangeArgs, record: ScheduleRecord, ctx: ToolContext) -> None:
    """Refuse a new goal the run may not write (item 4443): it is written where ``schedule_create`` would write it, in
    the chat the schedule goes on in, whose yeses and keys its firings have, and by who may make a schedule that runs as
    the same agent; and it is written over the goal the run read, whole, never over a newer one."""
    store: Store = ctx.runtime.store
    said: JsonObject = {"schedule_id": record.id}
    if record.options.command is not None:
        anew: str = "make the new one with schedule_create and delete this one"
        raise ToolInputError(f"this schedule runs a command, not a goal: {anew}", said)
    for key in (BRIEF_KEY, CHECKIN_KEY):
        if record.id in (await store.kv_get(key) or ""):
            raise ToolInputError("this schedule writes its goal itself: the user sets it under Dot comes to you", said)
    if ctx.agent_id is not None:
        held: tuple[str, ...] = (await store.get_agent(ctx.agent_id)).tools
        if record.options.agent_id != ctx.agent_id or (held and SCHEDULE_CREATE_TOOL not in held):
            raise ToolInputError("an agent rewrites only what runs as itself, and only if it may make schedules", said)
    await _refuse_elsewhere(record, ctx)
    # Masked as it is wherever a run reads it: what the run did not see it would lose.
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=False)
    if redact_known(record.goal, known) != record.goal:
        raise ToolInputError("its goal holds a secret you are not shown: the user rewrites it on the phone", said)
    if args.revision != schedule_revision(record):
        raise ToolInputError("its goal is another one by now: recall shows it as it stands, with its revision", said)


async def _classify_change(args: ChangeArgs, ctx: ToolContext) -> ActionInfo:
    record: ScheduleRecord = await ctx.runtime.store.get_schedule(args.schedule_id)
    if not args.sets_first and ctx.agent_id is not None:
        held: tuple[str, ...] = (await ctx.runtime.store.get_agent(ctx.agent_id)).tools
        if held and SCHEDULE_CHANGE_TOOL not in held:
            raise ToolInputError(
                "this agent may set what a schedule runs first (watch, precheck) and change nothing else of one",
                {"tool": SCHEDULE_CHANGE_TOOL, "agent_id": ctx.agent_id},
            )
    if record.options.toward is not None and not (args.enabled is not None and args.model_fields_set <= _SWITCH_ALONE):
        raise ToolInputError(
            "this schedule comes back to a plan of the user's and picks its own times: switch it off or delete it",
            {"schedule_id": record.id},
        )
    if args.sets_first:
        _check_first(args, record)
        if args.precheck is not None:
            await asyncio.to_thread(ready_check, args.precheck)
    zone: ZoneInfo = await schedule_zone(record.options, ctx.runtime.schedule_zone)
    await _refuse_looser(args, record, zone, ctx)
    if args.sets_first:
        return _action(SCHEDULE_WATCH_GRANT, _first_words(args, record), "low")
    if args.goal is not None:
        await _refuse_rewrite(args, record, ctx)
        # Judged as making one is (:func:`create_action`), with the whole goal on the card, under a name of its own: a
        # stop at either tool holds for it, and a yes to moving a schedule is none to what it does.
        return _action(SCHEDULE_GOAL_GRANT, "", "medium").model_copy(
            update={"summary": _change_words(args, record, zone, ctx), "target": f"schedule {record.id}"}
        )
    # Of this schedule alone: an "Always allow" given here is none for another one.
    return _action(SCHEDULE_CHANGE_TOOL, _change_words(args, record, zone, ctx), "low").model_copy(
        update={"target": f"schedule {record.id}"}
    )


async def _run_change(args: ChangeArgs, ctx: ToolContext) -> ToolResult:
    store: Store = ctx.runtime.store
    config: SchedulerConfig = ctx.runtime.config.scheduler
    fallback: ZoneInfo = ctx.runtime.schedule_zone
    record: ScheduleRecord = await store.get_schedule(args.schedule_id)
    zone: ZoneInfo = await schedule_zone(record.options, fallback)
    now: float = time.time()
    # Read again before anything is written: the card may have waited past the day, or the schedule changed meanwhile.
    skipped_to: float | None = (
        None if args.skip_until is None else _skipped_to(record, args, args.skip_until, zone, now)
    )
    on: bool = _turns_on(args, record)
    await _refuse_looser(args, record, zone, ctx)
    if args.sets_first:
        watch, precheck = watch_edit(args, record)
        plan: ScheduleRequest = edited_plan(record, watch, precheck, await read_outside(ctx)).model_copy(
            update={"written_over": schedule_revision(record)}
        )
        record = await edit_schedule(store, config, fallback, record.id, plan, on, now)
    elif args.goal is not None or args.cron is not None or args.at is not None:
        moved: ScheduleRequest = moved_plan(record, args, zone)
        if args.goal is not None:
            spoken: bool = bool(await store.events_of_kind(ctx.run_id, SPOKEN_EVENT, 1))
            outside: bool = await read_outside(ctx)
            moved = rewritten_plan(moved, args.goal, ctx.gate.lasting(), spoken=spoken, from_outside=outside)
            # Written over what the run read: an edit made while its card waited is not lost.
            moved = moved.model_copy(update={"written_over": args.revision})
        record = await edit_schedule(store, config, fallback, record.id, moved, on, now)
    elif on:
        record = await enable_schedule(store, config, fallback, record.id, now)
    else:
        record = await disable_schedule(store, record.id)
    if skipped_to is not None:
        record = await pause_schedule(store, record, skipped_to)
    await tell_schedules_changed(ctx.runtime.bus)
    # What the run wrote it knows; of a schedule it only moved, recall shows the goal with its revision.
    written: str = "" if args.goal is None else f" · revision {schedule_revision(record)}"
    return ok(f"Changed: {render_schedule(record, zone)}{written}")


def _change_tool() -> RegisteredTool:
    return make_live_tool(
        name=SCHEDULE_CHANGE_TOOL,
        description=(
            "Change a schedule in place: what it does, its time, off, on, paused until a date, or what it runs first. "
            "Never delete and create one for that."
        ),
        args_model=ChangeArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=_TIMEOUT_S,
        classify=_classify_change,
        run=_run_change,
    )


def build_schedule_tools() -> tuple[RegisteredTool, ...]:
    return (_create_tool(), _list_tool(), _delete_tool(), _change_tool())
