"""Resuming a run that a restart or a shutdown of the daemon cut off, or the end of the ``dotx`` command that drove it,
and handing the same note to a run that was blocked or failed, that the owner stopped, or that the owner said to
continue.

A resumed run is a new run on the same thread, of source :data:`RESUME_SOURCE`, with the goal, mode, model, reasoning
effort, approval mode and goal mode of the run it resumes. Its first message to the model is a note
(:func:`resume_note`): how that run stopped, its goal, the calls it was in, and its plan, which the
resumed run takes over. The note is that message, not a change to the system prompt. Each of those calls is told
apart by how it ended, from the run's events (it finished, it was cut off while it ran, or it had not started), and by
its policy kind, from its tool's ``prepare``, which classifies a call and runs nothing: a call whose tool only reads
may run again, any other may have changed something.

The owner's next message in a chat whose newest run was blocked, failed or cut off is told so too
(:func:`after_end_note`, item 4063), and the message decides whether to go on.

A run the owner stopped goes on by hand too (item 2278): Continue resumes it as any other, and the owner's next
message in its chat is told that it was stopped (:func:`after_stop_note`, in words of Dot's own), so that "go on" goes
on from there and a question is answered without the work starting over. Before, such a run could only be tried again,
which takes the chat back to before its message: every step it had taken was done a second time.

By hand, any run that :func:`can_resume` allows can be resumed. With ``[agent] resume = "safe"`` the daemon also resumes
on its own, when it starts, the runs that :func:`resumes_on_start` allows: a cut call that may have paid, sent or posted
holds a run back, any other is told in the note (item 1854). The calls are read from the store and classified by
:func:`interrupted_calls` and :func:`helpers_cut_calls`.
"""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from typing import Literal

from pydantic import JsonValue

from dotagent.agent.compact import pending_calls
from dotagent.agent.continuity import named_ids
from dotagent.agent.human_checks import CheckToPass, LeftCheck
from dotagent.agent.owner_words import said_text
from dotagent.agent.plan import PlanPayload, plan_lines
from dotagent.agent.progress import can_ask_user, question_mode
from dotagent.agent.reaction_words import HOLD_ENDED_EVENT, HOLD_EVENT
from dotagent.agent.verify import new_facts
from dotagent.config import ResumeMode
from dotagent.core.errors import DotError, FailureKind, NotFoundError, PolicyDenied, StoreError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.logs import get_logger
from dotagent.core.text import truncate_tail
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.desktop.types import DESKTOP_ACT_TOOL
from dotagent.llm.types import ToolCall
from dotagent.mcp.naming import PREFIX
from dotagent.policy.types import READ_ONLY_KINDS, ActionInfo, ActionKind, Flag
from dotagent.process_groups import GroupKind, GroupRecord
from dotagent.runtime import Runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.server import APP_MESSAGE_SOURCES
from dotagent.skills.types import SKILL_TOOL
from dotagent.store.db import Store
from dotagent.store.endings import NOT_CONFIRMED, Ending, classify_ending
from dotagent.store.models import RESUME_SOURCE as RESUME_SOURCE
from dotagent.store.models import WORKING_STATUSES, EventRecord, OwnerWord, ProofCheck, ResultStep, RunRecord
from dotagent.tools.base import PreparedCall, RegisteredTool
from dotagent.tools.context import ToolContext
from dotagent.tools.help import FIND_HELP_TOOL
from dotagent.tools.meta import ASK_SECRET_TOOL, ASK_USER_TOOL, MARK_PLAN_STEP_TOOL, UPDATE_PLAN_TOOL, USE_TOOLS_TOOL
from dotagent.tools.pages import SHOW_PAGE_TOOL
from dotagent.tools.recall import RECALL_TOOL

log = get_logger(__name__)

RESUMED_EVENT: str = "resumed"

# How many resumes back :func:`origin_source` follows a run to the one it goes on from.
RESUMES_FOLLOWED: int = 20


async def origin_run(runtime: Runtime, run: RunRecord) -> RunRecord | None:
    """The run ``run`` goes on from: itself, or, for a run that resumes another (:data:`RESUME_SOURCE`), the first run
    of the chain that is no resume, followed back through each one's ``resumed`` event, however many times it was
    resumed. ``None`` when the chain cannot be read (an event or a run gone, or more than :data:`RESUMES_FOLLOWED`
    resumes): the caller decides what an unknown origin means. Reads the store."""
    for _ in range(RESUMES_FOLLOWED):
        if run.source != RESUME_SOURCE:
            return run
        resumed: EventRecord | None = await runtime.store.last_event(run.id, RESUMED_EVENT)
        origin: JsonValue = None if resumed is None else resumed.data.get("from_run_id")
        if not isinstance(origin, str):
            return None
        try:
            run = await runtime.store.get_run(origin)
        except NotFoundError:
            return None
    return None


async def origin_source(runtime: Runtime, run: RunRecord) -> str | None:
    """The source of the run ``run`` goes on from (:func:`origin_run`), ``None`` when the chain cannot be read."""
    origin: RunRecord | None = await origin_run(runtime, run)
    return None if origin is None else origin.source


async def stored_origin_source(runtime: Runtime, run_id: str) -> str | None:
    """The origin of a saved run, or none if the run or its provenance cannot be read."""
    try:
        run: RunRecord = await runtime.store.get_run(run_id)
    except NotFoundError:
        return None
    return await origin_source(runtime, run)


async def origin_short_of_the_owner(runtime: Runtime, run: RunRecord) -> str | None:
    """The source :func:`origin_source` finds for ``run``, but stopping at a resume the owner made by hand (item 2027,
    the security review): that resume is their word, and :data:`RESUME_SOURCE` is returned for it, as the source a run
    they resumed is marked by. Followed back only through the resumes the daemon made on its own (the ``resumed``
    event's ``automatic``). ``None`` when the chain cannot be read. Reads the store."""
    for _ in range(RESUMES_FOLLOWED):
        if run.source != RESUME_SOURCE:
            return run.source
        resumed: EventRecord | None = await runtime.store.last_event(run.id, RESUMED_EVENT)
        if resumed is None:
            return None
        automatic: JsonValue = resumed.data.get("automatic")
        if automatic is False:
            return RESUME_SOURCE
        origin: JsonValue = resumed.data.get("from_run_id")
        if automatic is not True or not isinstance(origin, str):
            return None
        try:
            run = await runtime.store.get_run(origin)
        except NotFoundError:
            return None
    return None


# The policy kinds of calls that change nothing when they run again. A delegated run may have done anything its mode
# allows, so a delegation is not one of them, and neither is a ``meta`` call: that kind holds the tools that make an
# agent, show a notification or a page, ask the owner and end the run (item 552), which a second call does again.
REPEATABLE_KINDS: frozenset[ActionKind] = READ_ONLY_KINDS - {"delegate", "meta"}
# The ``meta`` tools that change nothing a second call would show twice: the plan and the groups of tools are set, not
# added to, a skill, the schedules and the help are only read, and a question or a secret whose card did not outlive
# the run (item 4382) is asked again.
REPEATABLE_META_TOOLS: frozenset[str] = frozenset(
    {
        UPDATE_PLAN_TOOL,
        MARK_PLAN_STEP_TOOL,
        USE_TOOLS_TOOL,
        SKILL_TOOL,
        "schedule_list",
        FIND_HELP_TOOL,
        ASK_USER_TOOL,
        ASK_SECRET_TOOL,
    }
)
# How much of what a card asks tells the call that opened it.
_TOLD_BY_CHARS: int = 60
# The tools that ask on a card, which may outlive the call that opened it (item 4382).
_CARD_TOOLS: frozenset[str] = frozenset({ASK_USER_TOOL, ASK_SECRET_TOOL})

# Tools a second call adds to again whatever the kind of the call: a page shown by its path is a read of its file (item
# 598), and a second call shows the page twice.
_ADDING_TOOLS: frozenset[str] = frozenset({SHOW_PAGE_TOOL})

# Tools whose classification looks at the screen as it is now, which can bring an application to the front: their calls
# are not classified again. None of their kinds only reads.
# ``browser_act`` classifies a click by the element of the tab's last snapshot, which a daemon that has just started
# does not hold: classified again, a click on "Pay now" would read as a click that raises nothing (item 1854).
# ``safari_act`` reads the desk's last read of the tab, which a later read of another page replaced (item 4093), and
# ``safari_eval`` the address of the chat's tab there, which that daemon does not hold either (item 4377).
_SCREEN_CLASSIFIED: frozenset[str] = frozenset({DESKTOP_ACT_TOOL, "browser_act", "safari_act", "safari_eval"})
_STEP_EVENT: str = "assistant"
_GROUP_NAMES: dict[GroupKind, str] = {
    "shell": "a shell command",
    "terminal": "a terminal session",
    "claude_code": "the Claude Code program",
    "codemode": "a code-mode script",
    "opencode": "OpenCode's server",
}
# What a stored event shows in place of what it does not hold whole: a masked secret, a long text cut in its middle, a
# blob told by its size.
_NOT_WHOLE: re.Pattern[str] = re.compile(r"\*\*\*|\[\d+ chars omitted\]|<\d+ chars>")
_ARGUMENTS_CHARS: int = 200
_RESULT_CHARS: int = 300

type CutOff = Literal["daemon_restarted", "daemon_shutdown", "process_ended", "process_died"]
# A run the owner can go on from: a cut-off, one that is blocked, one that failed, one they stopped, or one they said
# to continue.
type HandOff = Literal[
    "daemon_restarted",
    "daemon_shutdown",
    "process_ended",
    "process_died",
    "blocked",
    "failed",
    "unverified",
    "partial",
    "unaccepted",
    "stopped",
    "continued",
]
type CallEnd = Literal["succeeded", "failed", "cut_off", "not_started"]

_CUT_OFF_TEXT: dict[CutOff, str] = {
    "daemon_restarted": "the Dot daemon stopped while it ran (a crash, or a restart that did not wait for it)",
    "daemon_shutdown": "the Dot daemon was shut down while it ran",
    "process_ended": (
        "the dotx command that drove it was told to end while it ran (its terminal was closed, or it got SIGTERM)"
    ),
    "process_died": "the dotx command that drove it died while it ran (it was killed, or it crashed)",
}
# The endings :func:`cut_off_by` reads as a cut-off, as the store keeps them (``end_reason``).
CUT_OFF_ENDINGS: frozenset[CutOff] = frozenset(_CUT_OFF_TEXT)
_HANDOFF_TEXT: dict[HandOff, str] = {
    "blocked": "The run that worked on this goal is blocked.",
    "failed": "The run that worked on this goal failed.",
    "unverified": (
        "The run that worked on this goal ended not verified: it made an act that no call of it was seen to hold "
        "(its answer lists them). Look at each before you build on it."
    ),
    "partial": (
        "The run that worked on this goal ended partly done: its answer stands, and an outcome the owner asked for "
        "was not delivered (a plan or a ranked list they asked for was not shown as a page). Deliver it before you "
        "finish."
    ),
    "unaccepted": (
        "The run that worked on this goal ended not verified: the goal check did not accept its end, or could not "
        "check it (its words are under the answer). Do what they say is missing, and check it, before you finish."
    ),
    "stopped": "The owner stopped the run that worked on this goal, and now says to go on with it.",
    "continued": "The owner said to continue the run that worked on this goal.",
}


# How a run ended, as :func:`after_end_note` says it.
_ENDED_TEXT: dict[HandOff, str] = {
    "blocked": "is blocked",
    "failed": "failed",
    "unverified": "ended not verified (its answer lists acts that no call of it was seen to hold)",
    "partial": "ended partly done (an outcome the owner asked for was not delivered)",
    "unaccepted": "ended not verified (the goal check did not accept its end, or could not check it)",
    **{reason: f"was cut off ({text})" for reason, text in _CUT_OFF_TEXT.items()},
}


class InterruptedCall(FrozenModel):
    """A call of the step a run was in when it was cut off. ``arguments`` is the start of its arguments as JSON,
    ``kind`` its policy kind (``None`` when it cannot be told: an unknown tool, arguments its tool refuses, a check that
    looks at the screen), ``end`` how it ended according to the run's events, ``result`` the start of what it
    returned (empty unless it finished), and ``flags`` those its action raises (none when its kind cannot be told),
    which tell a call that may have sent something out (item 1206)."""

    tool: str
    arguments: str
    kind: ActionKind | None
    end: CallEnd
    result: str
    flags: tuple[Flag, ...] = ()
    helper_run_id: str | None = None


class OpenCard(FrozenModel):
    """A card that outlived the run that waited for it (item 4382): the tool that opened it, what it asks, and whether
    it asks for a website's login, whose title is Dot's and not in the call."""

    tool: str
    title: str
    sign_in: bool


class Resumption(FrozenModel):
    """What a resumed run takes over from the run it resumes: how that run stopped (a cut-off, or blocked, failed or
    continued), the calls it was in and its plan with its targets. ``automatic`` is true when the daemon
    resumed it on its own. ``identities`` are the ids of Dot's records that run named, empty when none are known."""

    from_run_id: str
    cut_off: HandOff
    automatic: bool
    calls: tuple[InterruptedCall, ...]
    plan: PlanPayload
    identities: tuple[str, ...] = ()
    # Whether the ledger and the progress ladder are restored from the run this goes on from. ``unsaid`` leaves the
    # note as it was before that snapshot existed.
    ladder: Literal["restored", "reset", "unsaid"] = "unsaid"
    # The work the run had going on its own (a shell command, a terminal session, a Claude Code program, a code-mode
    # script) that the daemon's start ended, as it outlived the daemon that started it (item 1670): one line each.
    stopped: tuple[str, ...] = ()
    # The proof checks of the run it goes on from (item 1853), which hold this run as they held that one.
    proof: tuple[ProofCheck, ...] = ()
    # The questions and secret cards that still wait on the chat (item 4382), of the run it goes on from and of those
    # that one went on from.
    open_cards: tuple[OpenCard, ...] = ()


def cut_off_by(run: RunRecord) -> CutOff | None:
    """How ``run`` was cut off: the daemon stopped while the run was active (a crash, or a restart that did not wait
    for the run), the daemon was shut down, the ``dotx`` command that drove the run was told to end (its terminal was
    closed, or it got SIGTERM), or that command died (it was killed, or it crashed). ``None`` when anything else ended
    the run, or the run has not ended."""
    match classify_ending(run.status, run.result, run.end_reason):
        case "daemon_restarted":
            return "daemon_restarted"
        case "daemon_shutdown":
            return "daemon_shutdown"
        case "process_ended":
            return "process_ended"
        case "process_died":
            return "process_died"
        case _:
            return None


def handoff_of(run: RunRecord) -> HandOff | None:
    """Why a new run on ``run``'s thread is handed its goal, its last step and its plan: it was cut off, it is blocked,
    it failed, or the owner stopped it after it had taken a step (item 2278). ``None`` for a run that ended done, one
    stopped before its first step, a delegated run, or a saved run in the retired Share mode. A scheduled
    run is handed off only when it was cut off, so it can be resumed by hand; a blocked, failed or stopped firing is
    the schedule's own next session, not this note."""
    if run.parent_run_id is not None or run.mode == "share":
        return None
    cut: CutOff | None = cut_off_by(run)
    if cut is not None:
        return cut
    if run.source == SCHEDULE_SOURCE:
        return None
    if run.status == "blocked":
        return "blocked"
    if run.status == "failed":
        ending: Ending = classify_ending(run.status, run.result, run.end_reason)
        if ending == "unverified":
            return "unverified"
        if ending == "partial":
            return "partial"
        return "unaccepted" if ending in NOT_CONFIRMED else "failed"
    stopped: bool = run.status == "cancelled" and classify_ending(run.status, run.result, run.end_reason) in (
        "stopped",
        "emergency_stop",
    )
    return "stopped" if stopped and run.steps > 0 else None


# The cuts of a run that the daemon's own end made: a crash, or a stop or restart of the daemon. A helper cut so is
# resumed when the daemon starts again (:func:`helper_not_resumed`).
RESTART_CUTS: frozenset[CutOff] = frozenset({"daemon_restarted", "daemon_shutdown"})
# What an action that reaches beyond the Mac raises: a message or mail, a post, an upload or data sent out, a payment, a
# project's change put live. A call of one that was cut while it ran keeps its run from going on by itself after a
# restart (item 1854), as a schedule's task with such a step is never tried again (``scheduler.recovery``).
SENT_OUT_FLAGS: frozenset[Flag] = frozenset(
    {
        "external_send",
        "message_send",
        "public_post",
        "social",
        "upload",
        "exfiltration",
        "financial",
        "release",
    }
)


def cut_by_restart(run: RunRecord) -> bool:
    """Whether ``run`` ended because the daemon itself ended: it crashed, or it was stopped or restarted."""
    cut: CutOff | None = cut_off_by(run)
    return cut is not None and cut in RESTART_CUTS


def helper_not_resumed(
    run: RunRecord,
    newest_run_id: str | None,
    calls: Sequence[InterruptedCall],
    resumed_before: bool,
    mode: ResumeMode,
    now: float,
    within_s: float,
) -> str | None:
    """Why the helper ``run``, which the daemon's own end cut off (:func:`cut_by_restart`) while it worked in the
    background for its chat, is not resumed when the daemon starts again; ``None`` when it is. It is not when resuming
    is off (``[agent] resume``), when it ended longer ago than ``[agent] resume_within_s`` (``within_s``), when another
    run went on in its chat since, when it was itself a resumption (a helper that brings Dot down is not resumed again
    and again, as a root run is not, :func:`resumes_on_start`), or when a cut call holds its run back
    (:func:`held_back`): it may already have acted outside Dot. Other cut calls are described in the note."""
    if mode == "off":
        return "resuming cut-off runs is off ([agent] resume)"
    if run.finished_at is None or now - run.finished_at > within_s:
        return "it was cut off longer ago than [agent] resume_within_s"
    if run.id != newest_run_id:
        return "another run went on in its chat"
    if resumed_before:
        return "it was itself resumed after a restart, and is not resumed twice"
    held: list[str] = [call.tool for call in calls if held_back(call)]
    if held:
        return f"an interrupted call may already have acted outside Dot ({', '.join(held)}); retrying could repeat it"
    return None


async def held_by_owner(store: Store, run_id: str) -> bool:
    """Whether the owner's ✋ on ``run_id`` still stands (4288): its newest hold event is the hold, not its
    end. Kept only as events, so a run cut off while held reads as held still."""
    events: list[EventRecord] = await store.events_of_kinds(run_id, (HOLD_EVENT, HOLD_ENDED_EVENT), 1)
    return bool(events) and events[0].kind == HOLD_EVENT


def can_resume(run: RunRecord, newest_run_id: str | None) -> bool:
    """Whether ``run`` may be resumed: it was cut off (any source, a schedule's firing included), or it is blocked,
    failed or was stopped by the owner after a step, and is not a scheduled run (:func:`handoff_of`), no other run
    started it, and it is the newest run still in its thread (``newest_run_id``, ``None`` once a rewind took them all
    out), so nothing went on after it there. The daemon resumes none of these on its own but a cut-off
    (:func:`resumes_on_start`): a run the owner stopped goes on only when they say."""
    return run.id == newest_run_id and handoff_of(run) is not None


def repeatable(call: InterruptedCall) -> bool:
    """Whether running ``call`` again changes nothing: its tool only reads, or is one of the ``meta`` tools that set
    what a second call sets again (:data:`REPEATABLE_META_TOOLS`); never a tool that adds again
    (:data:`_ADDING_TOOLS`)."""
    if call.tool in _ADDING_TOOLS:
        return False
    if call.kind == "meta":
        return call.tool in REPEATABLE_META_TOOLS
    return call.kind is not None and call.kind in REPEATABLE_KINDS


def held_back(call: InterruptedCall) -> bool:
    """Whether ``call``, cut while it ran, keeps its run from going on by itself after a restart (item 1854): it
    reaches beyond the Mac (a payment, a message or mail, a post, an upload, a release: :data:`SENT_OUT_FLAGS`), so it
    may have been done and a second try could do it twice, or its kind cannot be told, so it may be one of those (a
    click classified by the screen or a browser snapshot the new daemon does not hold). Any other cut call is told in
    the note, which says to check what it may have changed."""
    return call.end == "cut_off" and (call.kind is None or bool(SENT_OUT_FLAGS & set(call.flags)))


def resumes_on_start(run: RunRecord, newest_run_id: str | None, calls: Sequence[InterruptedCall]) -> bool:
    """Whether the daemon resumes ``run`` on its own when it starts: a run the owner started that may be resumed and
    that no cut call holds back (:func:`held_back`, item 1854). A call that finished is reported with its result and one
    that had not started did nothing, so neither counts. A run that the command line, a schedule or an evaluation
    started waits for the owner, and so does a resumed run: a run that brings the daemon down is not resumed again and
    again."""
    return (
        run.source in APP_MESSAGE_SOURCES
        and cut_off_by(run) is not None
        and can_resume(run, newest_run_id)
        and not any(held_back(call) for call in calls)
    )


# The ``meta`` tools whose finished step changed nothing a second run would do again: the plan and the groups of
# tools are set, not added to, and a skill, the schedules and the help are only read. A question that was asked
# (:data:`_CARD_TOOLS`, repeatable when a cut left it unasked) is not one of them: the owner saw it.
_QUIET_META_TOOLS: frozenset[str] = REPEATABLE_META_TOOLS - _CARD_TOOLS


def side_effect(tool: str, kind: str, flags: Sequence[str]) -> bool:
    """Whether a finished call of ``tool``, of a run or of a helper it delegated, did or may have done something a
    second run would do again: its action is no read (a write, a shell command, a message, a deletion, work handed
    to a helper, a kind that was not kept), it showed a page, it asked the owner, or it raised a flag of an action
    that reaches beyond the Mac (sent, paid, posted, uploaded, released). A call the gate refused is kept as its
    kind too, so it counts: nothing is retried on a guess that it did nothing."""
    if tool in _ADDING_TOOLS or SENT_OUT_FLAGS.intersection(flags) or "destructive" in flags:
        return True
    if kind == "meta":
        return tool not in _QUIET_META_TOOLS
    return kind not in REPEATABLE_KINDS


def retries_on_transient_end(
    run: RunRecord,
    newest_run_id: str | None,
    kind: FailureKind | None,
    steps: Sequence[ResultStep],
    open_calls: int,
) -> bool:
    """Whether ``run`` is tried once more on its own after the end it just reached (item 3251): a run the owner
    started in the app, still the newest of its chat, that a passing error of the model service ended (``kind`` is
    ``passing``: a provider error or a timeout, as :func:`dotagent.core.errors.failure_kind` tells them, and no
    other end: a lasting error, the plan's limit, the agent's own report, a stall, a limit and a goal check's no
    wait for the owner), and that made no tool call with a side effect (:func:`side_effect`, over its steps and
    its helpers') and left no call without a result, so nothing it already did is done twice. Once only: the try
    is a resumed run, whose source is no app message, so its own passing end is not retried. A schedule's firing
    keeps its own try (item 1206), a helper its parent's, and a run the daemon's shutdown cut off goes on at the
    next start as it did (item 1854), a continuation that redoes no finished step."""
    return (
        kind == "passing"
        and run.source in APP_MESSAGE_SOURCES
        and classify_ending(run.status, run.result, run.end_reason) == "failed"
        and can_resume(run, newest_run_id)
        and open_calls == 0
        and not any(side_effect(step.tool, step.kind, step.flags) for step in steps)
    )


def _opened(call: InterruptedCall, card: OpenCard) -> bool:
    """Whether ``card`` is the one ``call`` opened: of its tool, with what it asks in the call's arguments, which are
    kept by their start alone. One not told apart is asked again, and the new card takes the old one's place."""
    if call.tool != card.tool:
        return False
    if card.sign_in:
        return '"sign_in":true' in call.arguments
    return dumps_compact(card.title[:_TOLD_BY_CHARS])[1:-1] in call.arguments


def _call_line(call: InterruptedCall, cards: Sequence[OpenCard]) -> str:
    """How ``call`` ended; ``cards`` are those that still wait on the chat."""
    if call.helper_run_id is not None:
        return f"- A helper's {call.tool} call was interrupted and may already have acted; check with the helper."
    head: str = f"- {call.tool} {call.arguments}"
    match call.end:
        case "succeeded":
            return f"{head}: it finished and succeeded. Its result began: {call.result}"
        case "failed":
            return f"{head}: it finished and failed: {call.result}"
        case "not_started":
            return f"{head}: it had not started, so nothing of it ran."
        case "cut_off" if any(_opened(call, card) for card in cards):
            return f"{head}: its card still waits on the chat, so do not ask it again."
        case "cut_off" if repeatable(call):
            return f"{head}: it was cut off while it ran. It only reads, so it may run again."
        case "cut_off":
            return (
                f"{head}: it was cut off while it ran and may have changed something: check the state before you run "
                "it again."
            )


def resume_note(goal: str, resumption: Resumption) -> str:
    """The first message of a resumed run: how the run it resumes stopped, its goal, the calls it was in
    and its plan, the ids of Dot's records it named, and to go on from where it stopped. A cut-off uses the words it
    always has. The note is the opening message, not part of the system prompt."""
    if resumption.automatic and resumption.cut_off in _CUT_OFF_TEXT:
        # OpenClaw's words for the same moment (``session-restart-resume-prompt.ts``), as its runs follow (item 1854).
        lead: str = (
            "[system note] Dot restarted while you were working on this goal, and goes on with it now: "
            f"{_CUT_OFF_TEXT[resumption.cut_off]}. The conversation above holds every step it "
            "took. Before you repeat anything, check the current state of what was in progress (files, processes, "
            f"helpers, outside actions), then continue. Its goal:\n{goal}"
        )
    elif resumption.cut_off in _CUT_OFF_TEXT:
        lead = (
            f"[system note] The run that worked on this goal was cut off: {_CUT_OFF_TEXT[resumption.cut_off]}. You go "
            f"on with it; the conversation above holds every step it took. Its goal:\n{goal}"
        )
    else:
        lead = (
            f"[system note] {_HANDOFF_TEXT[resumption.cut_off]} You go on with it; the conversation above holds every "
            f"step it took. Its goal:\n{goal}"
        )
    parts: list[str] = [lead]
    if resumption.calls:
        parts.append(
            "The calls it was in, which the conversation may show as interrupted:\n"
            + "\n".join(_call_line(call, resumption.open_cards) for call in resumption.calls)
        )
    if resumption.open_cards:
        parts.append(
            "Asked and still waiting for the user, on cards on the chat:\n"
            + "\n".join(f"- {card.title}" for card in resumption.open_cards)
            + "\nThe answer reaches you as a message, or starts this task again. Go on with what does not need it; if "
            "nothing can, finish with success false and one line saying what waits on the card."
        )
    if resumption.plan.steps:
        parts.append(f"Its plan, which is your plan now:\n{plan_lines(resumption.plan)}")
    if resumption.stopped:
        parts.append(
            "Work it had going in the background outlived the Dot that started it and was stopped when Dot started "
            "again; it no longer runs, so start it again if it is still needed:\n"
            + "\n".join(f"- {line}" for line in resumption.stopped)
        )
    if resumption.identities:
        parts.append(
            "Ids of Dot's records named so far (read one back with recall): " + ", ".join(resumption.identities)
        )
    if resumption.ladder == "restored":
        parts.append(
            "Its ledger of actions and its progress ladder are restored, so do not start them over. Its limit of "
            "minutes and tokens starts again with this run."
        )
    elif resumption.ladder == "reset":
        parts.append("Its ledger of actions and its progress ladder start again: no snapshot of them could be read.")
    parts.append(
        "Pick up where it left off: do not redo what is done, check what a call that was cut off may have changed, and "
        "finish the goal."
    )
    return "\n\n".join(parts)


def after_stop_note(steps: int, calls: Sequence[InterruptedCall]) -> str:
    """What stands in front of the owner's next message in a chat whose newest run they stopped (item 2278): that the
    run was stopped and after how many steps, that its steps stand above, and what to do by what the message asks: go
    on from where it stopped (never from the start), answer a question without taking the work up again, or do
    something else. Then how the calls it was in ended, as counts. The message decides; the note takes
    over neither the plan nor the ledger, so that a question is not held to the stopped work.

    The note is Dot's own words and numbers, nothing of the stopped run's: not its goal (a channel's run was started
    by another's words), not what a call was given or returned, not its plan. The run this note opens is the owner's
    message and starts as trusted as one (item 952), so words a stopped run read from a page must not come back in a
    note of Dot's; they stand in the conversation above, as what its tools returned.

    On the owner's runs to 2026-11-30 a stopped run could only be tried again from before its message (five reads and
    two messages to bots done twice in one chat), and a question typed after a stop ("why did it take so long?") set
    the work off again for two hours without an answer."""
    parts: list[str] = [
        f"[system note] The owner stopped the run that was working in this chat, after {steps} "
        f"{'step' if steps == 1 else 'steps'}. The conversation above holds every step it took, with its goal and its "
        f"plan, and their results stand. {_what_the_message_asks('stopped')}"
    ]
    parts.extend(_interrupted_line(calls))
    return "\n\n".join(parts)


def after_end_note(
    reason: HandOff, steps: int, calls: Sequence[InterruptedCall], takes_plan: bool, stopped: int
) -> str:
    """What stands in front of the owner's next message in a chat whose newest run was blocked, failed or cut off (item
    4063): how it ended and after how many steps, what to do by what the message asks, and how the calls it had open
    ended. As :func:`after_stop_note`, it is Dot's own words and numbers, and the message decides: nothing in it
    tells the run to go on. ``takes_plan`` says that the run is handed the open plan of the run that ended, whose open
    steps would otherwise hold the finish of an answer to something else. ``stopped`` is how many process groups of
    that run the daemon's start ended.
    ``reason`` is any hand-off but the owner's stop and Continue, which have their own words."""
    after: str = "before it took a step" if steps == 0 else f"after {steps} {'step' if steps == 1 else 'steps'}"
    parts: list[str] = [
        f"[system note] The run that was working in this chat {_ENDED_TEXT[reason]} {after}. The conversation above "
        f"holds what it did, with its goal, and the results of its steps stand. {_what_the_message_asks('ended')}"
    ]
    if takes_plan:
        parts.append(
            "That run's plan is your plan now. If the message does not take its work up, mark its open steps skipped "
            "and plan only what the message asks."
        )
    parts.extend(_interrupted_line(calls))
    if stopped:
        parts.append(
            "Work it had going in the background was stopped when Dot started again and no longer runs: start it "
            "again only if the message needs it."
        )
    return "\n\n".join(parts)


def _what_the_message_asks(ended: str) -> str:
    """The choices a note leaves to the owner's message; ``ended`` says what became of the run."""
    return (
        "The owner's message below says what they want now:\n"
        f"- It says to go on, repeats the goal or corrects it: go on from where that run {ended}, with what the "
        "message changes. Do not start again, and do not repeat a step whose result is above; check first the state "
        "of what was in progress (a file half written, a page, a command, a helper).\n"
        "- It asks a question: answer it from what the conversation shows, and do not take the work up again unless "
        "the message asks for that.\n"
        "- It asks for something else: do that."
    )


def _interrupted_line(calls: Sequence[InterruptedCall]) -> list[str]:
    """How the calls a run had open ended, as counts; nothing when none was cut off or left to start."""
    cut: int = sum(1 for call in calls if call.end == "cut_off")
    waiting: int = sum(1 for call in calls if call.end == "not_started")
    if not cut and not waiting:
        return []
    ended: list[str] = [
        *([f"{cut} cut off while {'it' if cut == 1 else 'they'} ran"] if cut else []),
        *([f"{waiting} not started"] if waiting else []),
    ]
    return [
        f"Of the calls it was in, which the conversation may show as interrupted: {', '.join(ended)}. A call "
        "that was cut off may have changed something unless it only reads: check the state before you run it again."
    ]


def steps_not_held_note(tools: Collection[str]) -> str:
    """What a run is told after one of the notes above when the session it works in did not take every step of the
    run the note goes on from itself (item 4122): a session started anew is given Dot's note of the older part and
    the newest messages, a summary and a tail, and some results are left out of both, so the note's words about the
    conversation above holding every step are not true of it. This says what it holds instead, and where the rest
    can be read: a record the note names by id, with ``recall``, named only when ``tools``, the run's tools, hold
    it; no tool reads the run's own chat back, so a step not shown is checked against the state it touched or read
    at its source again. A session that holds every step is told none of this, and reads the note as it always
    has."""
    read_back: str = (
        f"a record the note names by id can be read back with {RECALL_TOOL}"
        if RECALL_TOOL in tools
        else "no tool of this run reads it back"
    )
    return (
        "[system note] Read the note above with this: this session did not take every step of that run itself. Of "
        "them it holds only what stands with this message: Dot's note of the older part and the newest messages "
        "above, where they are given, and the goal, plan and last calls the note itself names, where it names "
        f"them. A step or a result that is not shown there is not in this session; {read_back}. Before you repeat "
        "or build on such a step, check the current state of what it touched (files, pages, processes, outside "
        "actions) or read its source again, and do not treat a result you cannot see as known."
    )


def stopped_line(group: GroupRecord) -> str:
    """How a resumed run's note names a process group the daemon's start ended (item 1670): its kind, what it ran and
    when it started, on the owner's clock."""
    started: str = time.strftime("%H:%M:%S", time.localtime(group.started))
    return f"{_GROUP_NAMES[group.kind]} started at {started}: {group.what}"


def identities_of(messages: Sequence[str]) -> tuple[str, ...]:
    """The ledger ids of the newest continuity note among ``messages`` (newest last in the thread, so the last note
    wins). Empty when the thread was not compacted, or the note names none."""
    found: tuple[str, ...] = ()
    for text in messages:
        named: tuple[str, ...] = named_ids(text)
        if named:
            found = named
    return found


def resumed_event_data(resumption: Resumption) -> JsonObject:
    """The data of the ``resumed`` event: the run it resumes, how that run was cut off, whether the daemon resumed it
    on its own, and the calls it was in."""
    return {
        "from_run_id": resumption.from_run_id,
        "cut_off": resumption.cut_off,
        "automatic": resumption.automatic,
        "calls": [{"tool": call.tool, "end": call.end, "repeatable": repeatable(call)} for call in resumption.calls],
    }


def _field[T](event: EventRecord, key: str, kind: type[T]) -> T:
    value: JsonValue = event.data.get(key)
    if not isinstance(value, kind):
        raise StoreError(
            "a stored event lacks a field",
            {"run_id": event.run_id, "event_id": event.id, "kind": event.kind, "field": key},
        )
    return value


def _call_end(call_id: str, started: Collection[str], results: Mapping[str, EventRecord]) -> CallEnd:
    result: EventRecord | None = results.get(call_id)
    if result is not None:
        return "succeeded" if _field(result, "ok", bool) else "failed"
    return "cut_off" if call_id in started else "not_started"


def _result_start(result: EventRecord | None) -> str:
    return "" if result is None else truncate_tail(" ".join(_field(result, "text", str).split()), _RESULT_CHARS)


class _NoAnswers:
    """The gate of a call that is only classified, never run: nothing can be authorised through it."""

    async def authorize(self, info: ActionInfo, weighed: ActionInfo | None = None) -> str:
        raise PolicyDenied("a call that is only classified cannot be authorised", {"tool": info.tool})

    def add_instruction(self, text: str) -> None:
        raise PolicyDenied("a call that is only classified takes no instructions", {"chars": len(text)})

    def add_words(self, words: tuple[OwnerWord, ...]) -> None:
        raise PolicyDenied("a call that is only classified takes no instructions", {"words": len(words)})

    def lasting(self) -> tuple[OwnerWord, ...]:
        raise PolicyDenied("a call that is only classified holds no words of the owner", {})

    async def leave_check(self, info: ActionInfo, check: CheckToPass) -> LeftCheck:
        raise PolicyDenied("a call that is only classified leaves nothing to the owner", {"tool": info.tool})

    def ready_check(self, host: str) -> CheckToPass | None:
        raise PolicyDenied("a call that is only classified opens no window", {"host": host})

    def check_window_opened(self, host: str) -> None:
        raise PolicyDenied("a call that is only classified opens no window", {"host": host})


async def _action_of(call: ToolCall, context: ToolContext) -> ActionInfo | None:
    tool: RegisteredTool | None = context.runtime.registry.tools.get(call.name)
    if tool is None or call.name in _SCREEN_CLASSIFIED:
        return None
    try:
        prepared: PreparedCall = await tool.prepare(call.arguments, context)
    except (DotError, OSError, ValueError) as exc:
        log.warning("resume_call_unclassified", run_id=context.run_id, tool=call.name, error=str(exc))
        return None
    return prepared.action


def _interrupted(
    call: ToolCall, action: ActionInfo | None, started: Collection[str], results: Mapping[str, EventRecord]
) -> InterruptedCall:
    return InterruptedCall(
        tool=call.name,
        arguments=truncate_tail(dumps_compact(call.arguments), _ARGUMENTS_CHARS),
        kind=None if action is None else action.kind,
        end=_call_end(call.id, started, results),
        result=_result_start(results.get(call.id)),
        flags=() if action is None else action.flags,
    )


async def interrupted_calls(runtime: Runtime, run: RunRecord) -> tuple[InterruptedCall, ...]:
    """The calls of the interrupted run, and its helpers' calls that hold it for the owner."""
    calls, _ = await read_interrupted_calls(runtime, run)
    return calls


async def interrupted_calls_now(runtime: Runtime, run: RunRecord) -> tuple[InterruptedCall, ...]:
    """:func:`interrupted_calls` for what the owner starts, a message or a resume by hand, which is taken at once: a
    call of an MCP server that still connects after the daemon's start (item 4260) has no known kind, so the note in
    front of the run tells of it as one that may have acted."""

    async def as_they_stand() -> None:
        return None

    calls, _ = await _read_calls(runtime, run, as_they_stand)
    return calls


async def read_interrupted_calls(runtime: Runtime, run: RunRecord) -> tuple[tuple[InterruptedCall, ...], bool]:
    """:func:`_read_calls` for the choice whether ``run`` goes on by itself, which its calls' kinds decide: a call of an
    MCP server waits until those of the daemon's start stand (item 4260)."""

    async def servers_stand() -> None:
        await runtime.mcp.ready()

    return await _read_calls(runtime, run, servers_stand)


async def _read_calls(
    runtime: Runtime, run: RunRecord, servers_stand: Callable[[], Awaitable[None]]
) -> tuple[tuple[InterruptedCall, ...], bool]:
    """The calls ``run`` was in when it was cut off, and whether a previous restart already held it.
    Each call is told with how it ended and its policy kind; empty when it was in none.
    First the calls of its last step without a result at the end of the thread: those that had not ended when a stop
    cut the step, every call of the step after a crash (:func:`~dotagent.agent.compact.pending_calls`). Its events tell
    which of them started and which finished: every event after the step's ``assistant`` event, since a call's id is
    unique only within its step, the events of its calls that ended among them (item 351: read as many as the calls
    left, the newest were those of a call that ended after a cut one started, which then read as not started). When
    that event is missing, the step's message was stored and nothing of the step ran.

    Then the calls its events alone tell of (item 4221): each that began, never ended and is none of those. A run on the
    Claude plan or OpenCode puts each call into its thread with a result at once, and a call a code made stands in no
    thread. For a cut run, a helper's unresolved call that holds it back is named without its private arguments,
    unless that helper works now or the owner stopped it: no restart cut that call (item 4247).
    Reads the store."""
    store: Store = runtime.store
    calls: tuple[ToolCall, ...] = pending_calls(await store.load_messages(run.thread_id, 0)) if run.steps else ()
    step: EventRecord | None = await store.last_event(run.id, _STEP_EVENT) if calls else None
    started: set[str] = set()
    results: dict[str, EventRecord] = {}
    if step is not None and step.data.get("step") == run.steps:
        started = {
            _field(event, "call_id", str) for event in await store.events_of_kind_after(run.id, "tool_call", step.id)
        }
        results = {
            _field(event, "call_id", str): event
            for event in await store.events_of_kind_after(run.id, "tool_result", step.id)
        }
    in_step: set[str] = {call.id for call in calls} & started
    context: ToolContext = _judging(runtime, run)
    opened: list[EventRecord] = await store.open_calls(run.id)
    cut_tools: list[str] = [call.name for call in calls] + [str(event.data.get("tool")) for event in opened]
    if any(name.startswith(PREFIX) for name in cut_tools):
        await servers_stand()
    helper_calls: list[InterruptedCall] = []
    held = False
    if cut_off_by(run) is not None:
        held, helpers = await store.restart_cut_context(run.id, {e.run_id for e in opened if e.run_id != run.id})
        for event in opened:
            if event.run_id != run.id:
                helper: RunRecord | None = helpers.get(event.run_id)
                if helper is not None and (
                    helper.status in WORKING_STATUSES
                    or classify_ending(helper.status, helper.result, helper.end_reason) in ("stopped", "emergency_stop")
                ):
                    continue  # One that works now, or that the owner stopped: no restart cut its call (item 4247).
                call = await _cut_in_events(runtime, helper, event)
                if held_back(call):
                    # Only the classified tool label crosses the helper's chat; never its arguments or result.
                    tool = (
                        call.tool
                        if call.tool in runtime.registry.tools and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", call.tool)
                        else "unknown tool"
                    )
                    helper_calls.append(
                        call.model_copy(
                            update={"tool": tool, "arguments": "", "result": "", "helper_run_id": event.run_id}
                        )
                    )
    return (
        (
            *[_interrupted(call, await _action_of(call, context), started, results) for call in calls],
            *[
                await _cut_in_events(runtime, run, event)
                for event in opened
                if event.run_id == run.id
                and not (event.data.get("call_id") in in_step and "parent_call_id" not in event.data)
            ],
            *helper_calls,
        ),
        held,
    )


async def helpers_cut_calls(runtime: Runtime, run: RunRecord) -> tuple[InterruptedCall, ...]:
    """The calls the helpers of ``run``, and theirs, began and never ended, from their events (item 4209)."""
    return tuple(
        [
            await _cut_in_events(runtime, await runtime.store.get_run(event.run_id), event)
            for event in await runtime.store.open_calls(run.id)
            if event.run_id != run.id
        ]
    )


async def _cut_in_events(runtime: Runtime, run: RunRecord | None, begun: EventRecord) -> InterruptedCall:
    """The call of ``run`` that its ``tool_call`` event ``begun`` tells of and no result ended, judged from the
    arguments the event keeps. Its kind cannot be told where the event does not hold them whole (:data:`_NOT_WHOLE`),
    nor for a tool that is not Dot's (OpenCode's own)."""
    kept: JsonValue = begun.data.get("args")
    call: ToolCall = ToolCall(
        id=_field(begun, "call_id", str),
        name=_field(begun, "tool", str),
        arguments=kept if isinstance(kept, dict) else {},
    )
    whole: bool = isinstance(kept, dict) and _NOT_WHOLE.search(dumps_compact(kept)) is None
    action = await _action_of(call, _judging(runtime, run)) if whole and run is not None else None
    return _interrupted(call, action, (call.id,), {})


def _judging(runtime: Runtime, run: RunRecord) -> ToolContext:
    """What a call of ``run`` is judged in once the run is over: nothing runs and nobody answers in it."""
    return ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id=run.id,
        agent_id=run.agent_id,
        thread_id=run.thread_id,
        mode=run.mode,
        approvals=run.approvals,
        # Nobody answers here (``_NoAnswers``), so no answer reaches the run either.
        questions=question_mode(
            runtime.config.agent.questions,
            can_ask_user(run.source, run.parent_run_id, run.approvals, runtime.approvals.free),
            False,
        ),
        workspace=runtime.workspace,
        gate=_NoAnswers(),
        # What the run recorded of the owner's typed words is the only user text a resumed run can trust: its answers
        # were not kept with it, and its goal may be Dot's wording, a schedule's a run made or a continuation's
        # (item 2611).
        user_text=lambda: said_text(run.owner_words),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
        spawner=None,
    )
