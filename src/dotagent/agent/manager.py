"""Run lifecycle: start, queue, steer, cancel and finish agent runs, each in its own asyncio task."""

import asyncio
import contextlib
import json
import secrets
import sqlite3
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Coroutine, Iterator, Sequence, Set, Sized
from contextlib import AbstractAsyncContextManager, asynccontextmanager, contextmanager, nullcontext, suppress
from dataclasses import dataclass
from functools import partial, wraps
from pathlib import Path
from typing import Concatenate, Literal

from pydantic import JsonValue, ValidationError

from dotagent.agent import plan_limit_resumes
from dotagent.agent.approvals import QUESTION_SEVERITIES
from dotagent.agent.attachments import (
    ReactionAct,
    RunInbox,
    StoredAttachment,
    UserInput,
    load_attachments,
    message_with_attachments,
    steer_event,
)
from dotagent.agent.bounds import bounded_tools
from dotagent.agent.busy import OpenTask, RouteVerdict, is_separate, route_message
from dotagent.agent.chat_choices import (
    CHAT_APPROVALS,
    CHAT_MODEL,
    MessageChoices,
    ResumeChoices,
    approvals_since,
    first_chat_mode,
    message_choices,
    picked_over,
    resume_choices,
)
from dotagent.agent.chat_title import give_chat_title, thread_title, titles_chat
from dotagent.agent.command_run import run_command_firing
from dotagent.agent.first_text import measures_first_text, record_first_text
from dotagent.agent.first_words import tell_first_words, tells_first_words
from dotagent.agent.gate import HANDBACK_EVENT, TAINT_EVENTS, TAKEOVER_EVENT, RunGate, tainted_after
from dotagent.agent.group_talk import PeerLedger, answer_note, is_chatter, lead_note, message_note
from dotagent.agent.held_notes import dismiss_held_note, save_held_note
from dotagent.agent.held_secrets import SECRET_SEVERITY, card_names, grant_sign_in, sign_in_key
from dotagent.agent.helper_reports import (
    HELPER_RELEASED_EVENT,
    HELPER_RESUMED_EVENT,
    HELPER_SOURCE,
    MOST_DETACHED_PER_CHAT,
    DetachedHelper,
    cut_report_note,
    forget_detached,
    in_group_chat,
    keep_detached,
    kept_detached,
    late_report_note,
    plan_limit_of,
    report_in,
    reports_as_agent,
    unread_reports,
    works_on_note,
)
from dotagent.agent.helpers import MODEL_SWITCHED_EVENT
from dotagent.agent.human_checks import CheckToPass, check_of, ready_text
from dotagent.agent.keep_going import keep_going_ask
from dotagent.agent.kept_ends import KeptEnd, forget_end, keep_end, kept_run_ids, read_end
from dotagent.agent.lanes import (
    OPEN_TASK_S,
    ChatTask,
    RoutedMessage,
    SplitMessage,
    TaskWords,
    is_stop_only,
    moves_alone,
    new_task_words,
    prose_question,
    quoted_task,
    split_quote,
)
from dotagent.agent.limits import over_the_hop_limit
from dotagent.agent.loop import AgentRun, RunOpening, RunOutcome, TakenPlan, run_agent
from dotagent.agent.loop_state import LoopState, load_loop_state
from dotagent.agent.mode_words import resolve_mode_with_reason, resolved_mode
from dotagent.agent.noticing import MOST_HEARD, notice, notices
from dotagent.agent.orders import WorkDesk
from dotagent.agent.owed import ASSESSMENT_KEY, OutcomeAssessment, assessment_of, declare_owed, owed_ending
from dotagent.agent.owner_words import ANSWER_MARK, answer_words, lasting, said_text, typed_words, without_repeats
from dotagent.agent.owners import RunOwner, clear_gone_owners, other_owner_lock_exists, owner_alive
from dotagent.agent.parking import (
    EXACT_KEY,
    Parking,
    allowed_send_text,
    allowed_text,
    check_parking,
    handed_back_text,
    is_kept_send,
    parking_for,
    send_parking,
)
from dotagent.agent.phases import hold_reason_for_cutoff, shown_status
from dotagent.agent.picks import picked_groups, picks_problems, plugin_group
from dotagent.agent.plan import EMPTY_PLAN, PLAN_EVENT, PlanPayload, open_steps, plan_event_data, plan_from_event
from dotagent.agent.playbooks import (
    PlaybookEntry,
    list_playbooks,
    offered_to_run,
)
from dotagent.agent.progress import can_ask_user
from dotagent.agent.prompt import ON_A_CALL, READ_IN_A_CALL
from dotagent.agent.proof import limit_refused, proof_refused, run_checks
from dotagent.agent.question_cards import (
    CHAT_DECIDER,
    answerable_in_chat,
    answered_in_chat,
    answers_on_delivery,
    asked_before,
    close_answered_cards,
    goes_on_from,
)
from dotagent.agent.question_cards import HOP_CARD_KEY as HOP_CARD_KEY
from dotagent.agent.questions import OwnerAnswer, owner_answer, stored_options
from dotagent.agent.queue_follow import (
    ClaimEnd,
    FailedFollowAction,
    FollowAction,
    after_failed_retry,
    another_end_waits,
    claim_end,
    drain_blocked,
    end_waits_to_follow,
    failed_moves_queue,
    follow_queue_action,
    free_task_order,
    held_for_free_task,
    holds_for_free_task,
    late_message_text,
    several_chat_tasks,
    task_at_work,
    transient_retry_enabled,
    transient_retry_kind,
)
from dotagent.agent.reaction_words import ANSWER as ANSWER_MESSAGE
from dotagent.agent.reaction_words import RELEASE_NOTE, follow_up_goal, queued_reaction_note
from dotagent.agent.reported_back import ReportedBack, report_words
from dotagent.agent.resume import (
    CUT_OFF_ENDINGS,
    RESUME_SOURCE,
    RESUMED_EVENT,
    RESUMES_FOLLOWED,
    HandOff,
    InterruptedCall,
    OpenCard,
    Resumption,
    after_end_note,
    after_stop_note,
    can_resume,
    cut_by_restart,
    cut_off_by,
    handoff_of,
    held_back,
    held_by_owner,
    helper_not_resumed,
    helpers_cut_calls,
    identities_of,
    interrupted_calls,
    interrupted_calls_now,
    origin_short_of_the_owner,
    origin_source,
    read_interrupted_calls,
    resume_note,
    resumes_on_start,
    retries_on_transient_end,
    stopped_line,
    stored_origin_source,
)
from dotagent.agent.review import reviewer_for
from dotagent.agent.sign_ins import SignInCard, sign_in_card, site_of
from dotagent.agent.standby_programs import SPENT, next_program, spent_of, spent_reason
from dotagent.agent.stop_marks import StopMarks, stopped_between
from dotagent.agent.task_results import (
    TASK_RESULT_SENT_EVENT,
    HandedBy,
    TaskResultMark,
    TaskResultSent,
    UntoldTaskResult,
    forget_untold,
    keep_untold,
    lane_result_note,
    task_result_note,
    task_result_shown,
    untold_for,
)
from dotagent.agent.welcome import WELCOME_SOURCE
from dotagent.agent.work_report import WorkReport
from dotagent.agent.work_words import tell_work_words, tells_work_words
from dotagent.browser.remote_input import NO_INPUT, InputBatch, InputResult, InputTally, Pressed, ScreenHold
from dotagent.browser.session import BrowserSession
from dotagent.claude_code.run import run_in_claude_code
from dotagent.config import BrowserConfig, ResumeMode
from dotagent.core.cancel import uncancelled
from dotagent.core.errors import (
    BrowserError,
    ClaudeCodeMissing,
    ClaudeCodeRefused,
    ConfigError,
    DotError,
    FailSafeTriggered,
    FailureKind,
    HopLimitReached,
    InvalidValueError,
    MissingSecretError,
    ModelUnavailableError,
    NotFoundError,
    OpenCodeMissing,
    PolicyDenied,
    RestartingError,
    RunAlreadyEnded,
    RunCancelled,
    RunConflict,
    RunHoldLapsed,
    StartStopped,
    StoreError,
    UnreadableRowError,
    failure_kind,
)
from dotagent.core.first_word import bind_run, mark_steered
from dotagent.core.logs import get_logger
from dotagent.core.paths import failsafe_path, playbooks_dir, run_ends_dir, run_owners_dir
from dotagent.core.text import redact_json, redact_json_by, redact_known, truncate_middle, truncate_tail
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.drafts.service import fail_unsettled_drafts
from dotagent.evals import EVAL_SOURCE
from dotagent.llm.claude_code import CLAUDE_CODE_PROVIDER
from dotagent.llm.ollama import OllamaProvider
from dotagent.llm.router import ModelRef, offers_fast_mode, parse_model_ref
from dotagent.llm.traits import effective_effort
from dotagent.llm.types import (
    ONE_MESSAGE_LEVELS,
    WHOLE_RUN_AGENTS,
    ChatProvider,
    Effort,
    Message,
    ModelInfo,
    OneMessage,
    Speed,
    user_message,
)
from dotagent.memory.echo import echoed_notes
from dotagent.memory.supersede import Replacing
from dotagent.notify.owner import tell_owner
from dotagent.opencode.run import run_in_opencode
from dotagent.payments.keys import is_payment
from dotagent.payments.proof import PaymentProof
from dotagent.policy.chat_permits import EVERY_CHAT
from dotagent.policy.types import APPROVALS_STRICTEST_FIRST, ApprovalMode
from dotagent.proactive import INITIATIVE_SOURCE, NOTICE_SOURCE, REPLY_SOURCE, UNWATCHED_SOURCES, WATCHER_SOURCE
from dotagent.proactive.text import one_line
from dotagent.proactive.watchers import WatcherWake
from dotagent.process_groups import TERM_GRACE_S, GroupRecord, stop_orphans
from dotagent.runtime import Runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.scheduler.history import OWNER_WAIT_NOTED_EVENT
from dotagent.secrets import known_secrets
from dotagent.server import APP_MESSAGE_SOURCES, CLI_SOURCE, REVIEW_SOURCE, UI_SOURCE, VOICE_SOURCE
from dotagent.skills.catalog import load_skills
from dotagent.skills.types import Skill, SkillCatalog
from dotagent.store.db import RESTART_RESUME_HELD_EVENT, Store, unreadable_reason
from dotagent.store.endings import (
    PREFIX_EMERGENCY_STOP,
    PREFIX_INTERNAL_ERROR,
    RESULT_COMMAND_DIED,
    RESULT_EMERGENCY_STOPPED,
    RESULT_NOT_STARTED,
    RESULT_PROCESS_ENDED,
    RESULT_SHUTDOWN,
    RESULT_STOPPED,
    Ending,
    classify_ending,
)
from dotagent.store.models import (
    COMMAND_MODEL,
    COMMAND_PROVIDER,
    NO_PICKS,
    OCCUPIED_STATUSES,
    SPOKEN_EVENT,
    UNATTENDED_EVENT,
    UNTRUSTED_REPLAY_SOURCES,
    WORKING_STATUSES,
    AgentRecord,
    ApprovalRecord,
    ChatChoices,
    EventRecord,
    FollowUpOf,
    ListedHelper,
    MemoryRecord,
    ModeAudit,
    OwnerWord,
    ProofCheck,
    QueuedMessage,
    RunMade,
    RunMode,
    RunPicks,
    RunRecord,
    RunStatus,
    ScheduleCommand,
    SentClaim,
    TeamRecord,
    ThreadRecord,
    ThreadSummary,
    WorkingRun,
)
from dotagent.terminal.session import TerminalSession, ended_notices
from dotagent.tools.context import ChatNote, DelegateOutcome
from dotagent.tools.delegate import DELEGATE_SOURCE, needs_of
from dotagent.tools.groups import group_of, groups_of
from dotagent.tools.meta import ASK_USER_TOOL, MID_RUN_KEY
from dotagent.tools.registry import tools_for_mode
from dotagent.tools.team import TEAM_SOURCE, member_chat

log = get_logger(__name__)
# The calls of a run whose arguments the trace of its notes reads (item 1715), the newest.
_TRACED_CALLS: int = 200
# A request of its own sent to a chat at work (item 915): the event of the line that leads to its chat, how long the
# main model has to say so (the owner's send waits for it; it answers in about 2 s, and a later answer leaves the
# message where it was sent), and how much of the message the line says.
STARTED_BESIDE_EVENT: str = "started_beside"
_BESIDE_JUDGE_S: float = 5.0
_BESIDE_LINE_CHARS: int = 160
# What a lane's first run is given of its chat (item 1984): the chat's newest runs of the owner's (its tasks' too), each
# the owner's words and Dot's reply, so much of each.
_LANE_CONTEXT_RUNS: int = 12
_LANE_CONTEXT_CHARS: int = 1500
# A note a run sent to the run at work in another chat (item 957): the event of the line its page draws there, and how
# much of the note the line keeps.
CHAT_NOTE_EVENT: str = "chat_note"
_CHAT_NOTE_LINE_CHARS: int = 600

# The live event that tells the pages a chat's queue changed (item 148); it carries the chat's id.
QUEUE_CHANGED_EVENT: str = "queue_changed"
# The live event that tells the pages a chat's terminal sessions changed (item 229); it carries the chat's id.
TERMINALS_CHANGED_EVENT: str = "terminals_changed"
# The source of the run that tells a chat that its command in the background ended (item 229).
BACKGROUND_SOURCE: str = "background"
# The card the hop limit leaves (item 1741) carries ``HOP_CARD_KEY`` (agent/question_cards.py), by which a second one is
# not left while one stands, and no run takes it for a question of its own.
HOP_CARD_ALLOW: str = "Allow once"
HOP_CARD_STOP: str = "Stop"
_HOP_GOAL_CHARS: int = 200
# How many stop counters and hop notices (:meth:`RunManager._forget_drive`, item 3102) this process keeps past a
# busy spell: when its last drive ends and more remain, both are forgotten whole. The stop counters carry an
# epoch with them, so a capture taken before the forgetting still mismatches after it (the epoch moved) and no
# Stop is missed; a hop told again is only a second warning of the same kind.
_IDLE_COUNTERS_KEPT: int = 256
# How many of the messages a Stop named as still on their way are remembered (item 3918), until each has come.
_ON_THE_WAY_KEPT: int = 1000
# The source of the run that tells the lead's chat that a work order it gave came back while no run of it worked
# (item 1075): its goal is Dot's note, and it reads the agent's answer first.
WORK_ORDER_SOURCE: str = "work_order"
# In a run's ``run_queued``: the run whose card's answer started it (item 4382).
ANSWERS_RUN: str = "answers_run"
# How often the daemon stores the ends the store refused and looks for the runs of dotx commands that died
# (:meth:`RunManager.watch_commands`).
COMMAND_CHECK_S: float = 30.0
# How often the daemon tells its pages what the runs of dotx commands store (:meth:`RunManager.relay_elsewhere`), and
# how often a process that drives runs reads the stops and the answers asked of them through another process
# (:meth:`RunManager._answer_asks`).
RELAY_S: float = 0.5
ASK_CHECK_S: float = 0.5
# The key of the store that names the runs of other processes the owner's emergency stop asked to stop, with when it
# asked (:meth:`RunManager.emergency_stop`): the process that reads such an ask ends the run as the emergency stop
# (item 553), as a plain ask ends it as a stop. A mark nobody answered, its process gone, lapses after a day.
EMERGENCY_ASKS_KEY: str = "emergency_stop_asks"
_EMERGENCY_MARK_S: float = 86_400.0
# The most stored events one relay tells; the rest follow with the next.
_RELAY_PAGE: int = 500
# Why a pending approval expired: its run was closed when the daemon started, or when its dotx command was found dead.
_EXPIRED_ON_START: str = "daemon restarted"
# How long after the Claude plan's window resets a chat waiting on it is woken for its helpers' reports (item 1669).
_AFTER_RESET_S: float = 30.0
_EXPIRED_COMMAND_DIED: str = "its dotx command died"
_RESULT_CHARS: int = 20_000
# What a run's end stores in place of its answer, its need and the words of its error when the secrets they are masked
# of cannot be read (item 3723): unmasked, they could hold a value of the secrets file.
_WITHHELD: str = "(withheld: Dot could not read its secrets file to mask this)"
# How much of a run's result a refusal to resume it shows.
_REFUSED_RESULT_CHARS: int = 200
# The earlier runs of a thread whose goals count as the user's instructions to a reviewer.
THREAD_INSTRUCTION_RUNS: int = 30
# The sources of runs whose goals are not the owner's words, which no reviewer takes as an instruction, in the run or in
# a later run of its chat: the notice of a command in the background (item 229), a run of Dot's own initiative (item
# 715), and a resumed run, whose goal is the goal of the run it resumes, which counts or not as that run's does (the
# code review of item 715: a resume of Dot's own run made its words the owner's), and an agent's first meeting with the
# owner, whose goal is Dot's words around the agent's name and role, which a run may have written (item 993).
_NOT_THE_OWNERS_WORDS: frozenset[str] = frozenset(
    {
        BACKGROUND_SOURCE,
        INITIATIVE_SOURCE,
        RESUME_SOURCE,
        REPLY_SOURCE,
        WELCOME_SOURCE,
        WORK_ORDER_SOURCE,
        HELPER_SOURCE,
        *UNTRUSTED_REPLAY_SOURCES,
    }
)
# The sources of runs and chats nobody watches or that are Dot's own (item 860): a chat one of them opened is not the
# owner's, and a run one of them started in the owner's chat has no owner there to answer. Not the run that tells a
# chat its command in the background ended (``BACKGROUND_SOURCE``): it goes on with the owner's chat, under their eyes
# (the independent review of item 860: a mail its run had put off until a command ended went out unasked).
_NOBODY_WATCHES: frozenset[str] = UNWATCHED_SOURCES | {NOTICE_SOURCE, EVAL_SOURCE}
# The sources of the runs nobody started (item 2016), whose processes keep the sandbox in every mode while [shell]
# sandbox_unattended holds: a schedule's firing, a watcher's run, a run of Dot's own initiative, a run handed a
# mail's reply, and a watcher's notice.
# An eval's task stands for the owner's message (``OWNER_SOURCES``), and is the owner's.
_NOBODY_STARTED: frozenset[str] = UNWATCHED_SOURCES | {NOTICE_SOURCE}
# The sources of the runs that go on in a chat without a message of the owner's: one is unattended in a chat a source of
# :data:`_NOBODY_STARTED` opened, and the owner's in theirs.
_CARRIED_SOURCES: frozenset[str] = frozenset({BACKGROUND_SOURCE, WORK_ORDER_SOURCE, HELPER_SOURCE, WELCOME_SOURCE})
# The sources of a message the owner sends from the pages (typed or spoken) or with ``dotx``: the ones told of a run
# they stopped (item 2278). A code review's and an eval's goal stand for no next message of the owner's.
_SAID_SOURCES: frozenset[str] = frozenset({*APP_MESSAGE_SOURCES, CLI_SOURCE})
# How many of a chat's newest runs a run of :data:`_CARRIED_SOURCES` reads to find the run it goes on from.
_CARRIED_RUNS_READ: int = 20
# The title of the tell that a helper ended without reading a message of the owner's (item 4085).
NOT_READ_TITLE: str = "A helper did not read your message"


def unattended_origin(origin: str | None, opener: str | None) -> bool:
    """Whether a run whose chain began with a run of the source ``origin`` (:func:`dotagent.agent.resume.origin_source`)
    in a chat the source ``opener`` opened is one nobody started (item 2016): a source of
    :data:`_NOBODY_STARTED`, or one of :data:`_CARRIED_SOURCES` in a chat such a source opened. An origin that
    cannot be read (``None``) is unattended: the sandbox it keeps seals Dot's own files and asks nothing."""
    if origin is None or origin in _NOBODY_STARTED:
        return True
    return origin in _CARRIED_SOURCES and opener in _NOBODY_STARTED


def _owners_message(parent: "RunHandle | None", source: str, opening: RunOpening) -> bool:
    """Whether a run is started by a message of the owner's own: no run delegated it, it goes on from no run whose
    words it reads (``opening.carried``: a schedule's firing, a kept step's answer, a reaction's follow-up), resumes
    none, no stranger's words set it off, and its source is neither one whose goal is not their words nor one nobody
    watches (item 952: such a message clears what a chat kept marked)."""
    return (
        parent is None
        and not opening.carried
        and opening.resumed is None
        and not opening.tainted
        and source not in _NOT_THE_OWNERS_WORDS
        and source not in _NOBODY_WATCHES
    )


@dataclass(frozen=True)
class RunHandle:
    run_id: str
    thread_id: str
    parent_run_id: str | None
    task: asyncio.Task[None]
    gate: RunGate
    cancel: asyncio.Event
    inbox: RunInbox
    finished: asyncio.Event


@dataclass(frozen=True)
class _Launching:
    """A run stored and being launched on ``thread_id``; ``over`` is set once its handle is registered or its start
    failed."""

    thread_id: str
    over: asyncio.Event


@dataclass(frozen=True)
class _Hold:
    """A run the owner holds (item 479): the hold their input from the screen goes through, and the browser session
    its page is in, found when the hold began, so that ending the hold waits on nothing."""

    hold: ScreenHold
    browser: BrowserSession


@dataclass(frozen=True)
class ChatSoFar:
    """What a new lane is given of its chat (:meth:`RunManager._chat_so_far`): the words, whether a run of the chat or
    a lane they come from ever read content third parties can author, and whether one of the runs copied ended so."""

    text: str
    read_outside: bool
    ended_tainted: bool


@dataclass(frozen=True)
class _LeftEnd:
    """The end of a run that the store refused when the run ended, as it is to be stored: its status, its result, what
    it needs from the owner, and the data of its ``run_finished`` event."""

    run: RunRecord
    status: RunStatus
    result: str
    needs: str
    data: JsonObject
    reason: Ending


class FollowedUp(FrozenModel):
    """Where the follow-up of a reaction went (item 586): the run it started, or the message it waits as in the chat's
    queue behind the run at work."""

    run: RunRecord | None
    queued: QueuedMessage | None


def run_way(provider: str) -> Callable[[AgentRun], Awaitable[RunOutcome]]:
    """How a run on a model of ``provider`` works: whole in OpenCode's own agent for Zen's free models (item 283),
    whole in Claude Code for the owner's Claude plan (item 1013), a command schedule's firing with no model (item 2323),
    else in Dot's own loop."""
    if provider == COMMAND_PROVIDER:
        return run_command_firing
    match provider:
        case "opencode":
            return run_in_opencode
        case "claude_code":
            return run_in_claude_code
        case _:
            return run_agent


def run_inbox(runs_on: str) -> RunInbox:
    """The inbox of a run on the model ``runs_on``. A command schedule's firing asks no model, so nothing reads a note
    put there: it takes none, and whoever has one keeps it or says it reached nobody."""
    inbox: RunInbox = RunInbox()
    if parse_model_ref(runs_on).provider == COMMAND_PROVIDER:
        inbox.close_notes()
    return inbox


def _said_of(run: RunRecord) -> str:
    """What a run of a chat said, as a new lane is told it (item 1984): its reply, or how it stands when it has none."""
    if run.status in WORKING_STATUSES:
        return "(still at work)"
    if run.result.strip() != "":
        return truncate_middle(run.result, _LANE_CONTEXT_CHARS)
    return {"cancelled": "(stopped)", "failed": "(failed)", "blocked": "(blocked)"}.get(run.status, "(no reply)")


def _task_words(tasks: list[ChatTask]) -> tuple[TaskWords, ...]:
    """The words of each task's messages a quote may name (item 2012)."""
    return tuple(TaskWords(thread_id=task.thread_id, texts=task.texts) for task in tasks)


def message_words(text: str, source: str) -> tuple[OwnerWord, ...]:
    """The owner's words a message ``text`` that starts a run of ``source`` carries (item 2611): the message itself, a
    message of theirs (the app, the phone, ``dotx run``, iMessage, a post of theirs, a quote of a task); none for a run
    of Dot's words (:data:`_NOT_THE_OWNERS_WORDS`), which these ways of starting are not, but by mistake."""
    return () if source in _NOT_THE_OWNERS_WORDS else typed_words(text)


def _answer_text(question: ApprovalRecord, answer: str) -> str:
    """The user's message that carries the answer to a question a run left."""
    return f"Answer to your question “{question.summary}”: {answer}"


def _answer_said(answer: str) -> str:
    """The answer to a run's question as the goal of the run it starts holds it: the answer alone, never the question,
    which the run wrote and a page it read may have written (the review of 2026-11-01)."""
    return f"{ANSWER_MARK}{answer}"


def _log_late_message_not_kept(run: RunRecord, sent: UserInput) -> None:
    """Log, with the error being handled, that the store refused to keep ``sent``, a message that reached the ended
    ``run`` too late (item 2737): called only from inside an ``except``, as ``log.exception`` reads the error there."""
    log.exception(
        "late_message_not_kept",
        run_id=run.id,
        thread_id=run.thread_id,
        question_id=sent.question_id,
        of_dot=sent.of_dot,
        reaction=sent.reaction,
    )


def _dismissed_input(question: ApprovalRecord) -> UserInput:
    """What the run at work that asked ``question`` while it worked reads once the owner dismissed its card (item 2457):
    Dot's words, which vouch for nothing and which the main model reads as no instruction of the owner's."""
    return UserInput(
        text=(
            f"The user dismissed your question “{question.summary}” without an answer: decide it yourself with your "
            "best judgement, say your pick in one line, and go on."
        ),
        files=(),
        question_id=question.id,
        vouches=False,
        said="",
        # Named by the question, as an answer is: the card's own fold shows the dismissal, so a page draws no line of
        # it.
        answers_question=True,
    )


def _answer_files_input(question: ApprovalRecord, files: tuple[StoredAttachment, ...], source: str) -> UserInput:
    """The files that go with the answer to the ``question`` a run waits on (item 4423): the run has the answer from its
    call, and reads these before its next step. The words are Dot's, and clear no mark of outside content."""
    return UserInput(
        text=f"The user sent these with the answer to your question “{question.summary}”.",
        files=files,
        question_id=question.id,
        vouches=False,
        said="",
        answers_question=True,
        answer=question.note,
        answered_by=source,
    )


def _answer_input(
    question: ApprovalRecord,
    asked: RunRecord,
    answer: str,
    source: str,
    ended_tainted: bool,
    files: tuple[StoredAttachment, ...],
) -> UserInput:
    """The owner's ``answer`` to the ``question`` the run ``asked`` left, as the input of the run at work that takes it:
    the run that asked, or the run that goes on with its task (item 2280). The answer to one a run the owner watches
    left vouches for nothing (item 508, :meth:`RunManager._carry_on`), and marks the run that takes it as the run that
    asked was when it ended (``ended_tainted``), whose words the question is, as a run it starts is marked."""
    vouches: bool = not can_ask_user(asked.source, asked.parent_run_id, asked.approvals)
    # What the owner typed is their instruction; what they picked is Dot's wording they chose (item 2610).
    told: OwnerAnswer = owner_answer(stored_options(question.args), answer)
    return UserInput(
        text=_answer_text(question, answer),
        files=files,
        question_id=question.id,
        vouches=vouches,
        taints=ended_tainted and not vouches,
        said=f"{ANSWER_MARK}{told.written}" if told.written else "",
        picks=told.picked,
        answers_question=True,
        answer=answer,
        answered_by=source,
    )


def kept_answer_words(record: ApprovalRecord, note: str) -> tuple[str, str | None]:
    """What the run the owner's yes to the step ``record`` kept for them reaches is told (items 482, 483, 922), with
    their ``note``: Dot's words, which vouch for nothing, and the fingerprint of a kept send it may do once (``None``
    for any other step). A human check they are ready to pass now (item 4080), a hand-off they did themselves, a send
    of a chat of Dot's own initiative (done exactly as its card showed it once, when the card showed all of it), or a
    step allowed once."""
    check: CheckToPass | None = check_of(record.args)
    if check is not None:
        return ready_text(record.id, check, note), None
    if record.severity == "handoff":
        return handed_back_text(record.id, note), None
    if is_kept_send(record.args):
        exact: bool = record.args.get(EXACT_KEY) is True
        return allowed_send_text(record.id, record.summary, note, exact), record.digest if exact else None
    return allowed_text(record.id, note), None


def saved_secret_words(record: ApprovalRecord) -> str:
    """What the run is told when the owner saved the secrets of the card ``record`` a run left (item 4040): Dot's words,
    which vouch for nothing, with the names the chat's commands read, or the login to fill (item 4378), and never a
    value. Pure."""
    card: SignInCard | None = sign_in_card(record.args)
    if card is not None:
        return (
            f"[Dot] The user typed the login for {site_of(card.website)} on the card: on its sign-in page call "
            f"browser_fill_login with login {sign_in_key(card.website)!r} (24 hours). Go on with what waited for it; "
            "do not repeat what is already done."
        )
    names: list[str] = card_names(record.args)
    them: str = "it" if len(names) == 1 else "them"
    return (
        f"[Dot] The user saved {', '.join(f'${name}' for name in names)} on the card: this chat's shell and terminal "
        f"commands read {them} for 24 hours. Go on with what waited for {them}; do not repeat what is already done."
    )


def _still_open_note(questions: Sequence[ApprovalRecord]) -> str:
    """What the run an answer starts is told of the other questions the run that asked left, which the owner has not
    answered yet (item 2280): their answers come as messages while it works, so it does not ask them again. Empty when
    none is open. The questions are quoted as the answer's own question is (:func:`_answer_text`)."""
    if not questions:
        return ""
    quoted: str = "; ".join(f"“{question.summary}”" for question in questions)
    return (
        f"\n\n[system note] Your other questions still wait for the owner's answer: {quoted}. The owner may answer"
        " them while you work, and each answer comes as a message: do not ask them again, and go on with what does"
        " not need them."
    )


def model_to_go_on_with(model: str) -> str | None:
    """The model a run that goes on from a run on ``model`` takes (an answer to a step it kept, the chat's next
    message): the same, but for a command schedule's firing (item 2323), whose run carries its command alone and asks
    no model; a run that goes on from it takes the configured main model (``None``), as a run of the command provider
    with no command fails at once (item 2377)."""
    return None if parse_model_ref(model).provider == COMMAND_PROVIDER else model


def tab_kept_after_run_s(run: RunRecord, needs: str, browser: BrowserConfig) -> float:
    """How long the current tab of the chat of ``run`` stays open once the run has ended (items 696 and 2152); its
    other tabs close at once. No time at all for a helper's chat, which no message continues. ``tab_idle_s`` for a run
    that ended needing something of the owner (``needs``, what its finish call said it needs: a sign-in or a code to
    type in its page), which the owner's answer goes on from. Else ``keep_tabs_after_run_s``, 0 by default: the run is
    done with its tabs, and every one of them closes."""
    if run.parent_run_id is not None:
        return 0.0
    if needs.strip():
        return browser.tab_idle_s
    return browser.keep_tabs_after_run_s


@dataclass(frozen=True)
class _DriveEnd:
    """How a driven run ended (:meth:`RunManager._drive`), before :meth:`RunManager._close` records it."""

    status: RunStatus = "failed"
    result: str = ""
    needs: str = ""
    error: JsonObject | None = None
    restated: tuple[int, ...] = ()
    goal_blocked: bool = False
    pending_questions: int = 0
    pending_approvals: int = 0
    wait_noted: bool = False
    given_reason: Ending | None = None
    assessment: OutcomeAssessment | None = None


def _outcome_end(outcome: RunOutcome, assessment: OutcomeAssessment | None) -> _DriveEnd:
    """Hold ``outcome`` to ``assessment`` (item 2581): an undelivered owed finish becomes a partial failure."""
    given_reason: Ending | None = (
        None
        if assessment is None
        else owed_ending(outcome.status, outcome.result, outcome.needs, outcome.owner_questions, assessment)
    )
    return _DriveEnd(
        status="failed" if given_reason is not None else outcome.status,
        result=outcome.result,
        needs=outcome.needs,
        restated=outcome.restated,
        goal_blocked=outcome.goal_blocked,
        pending_questions=outcome.pending_questions,
        pending_approvals=outcome.pending_approvals,
        wait_noted=outcome.wait_noted,
        given_reason=given_reason,
        assessment=assessment,
    )


def _dot_error_end(exc: DotError, stop_result: str) -> _DriveEnd:
    """Turn a :class:`DotError` into the stored status, result and error payload of the run it ended."""
    if isinstance(exc, RunHoldLapsed):
        return _DriveEnd(status="cancelled", result=exc.message)
    if isinstance(exc, RunCancelled):
        return _DriveEnd(status="cancelled", result=stop_result)
    if isinstance(exc, FailSafeTriggered):
        return _DriveEnd(status="cancelled", result=f"{PREFIX_EMERGENCY_STOP}{exc.message}")
    if isinstance(exc, RunAlreadyEnded):
        return _DriveEnd(status="failed", result=exc.message)
    kind: FailureKind = failure_kind(exc)
    error: JsonObject = {"message": exc.message, "context": exc.context, "kind": kind}
    spent: str | None = spent_reason(exc)
    if spent is not None:
        error[SPENT] = spent
    return _DriveEnd(status="failed", result=exc.message, error=error)


def _crash_end(exc: Exception) -> _DriveEnd:
    """Turn an unexpected exception into a failed run end with its internal-error prefix."""
    return _DriveEnd(status="failed", result=f"{PREFIX_INTERNAL_ERROR}{type(exc).__name__}: {exc}")


def _log_dot_error(run_id: str, exc: DotError) -> None:
    """Log a :class:`DotError` that ended ``run_id``; stops log nothing and plan/safeguard refusals warn."""
    if isinstance(exc, RunCancelled | FailSafeTriggered):
        return
    if isinstance(exc, RunAlreadyEnded):
        log.warning("run_ended_before_it_started", run_id=run_id)
        return
    kind: FailureKind = failure_kind(exc)
    if kind == "plan_limit" or isinstance(exc, ClaudeCodeRefused):
        log.warning("run failed", run_id=run_id, error=exc.message, context=exc.context, kind=kind)
    else:
        log.error("run failed", run_id=run_id, error=exc.message, context=exc.context, kind=kind)


@dataclass(frozen=True)
class _EndWords:
    """The words of a run's end as they are stored (:func:`_end_words`): its answer, what it needs and its error, and
    the answer its ending is told by, which is never stored."""

    result: str
    needs: str
    error: JsonValue
    told: str


def _withhold(text: str) -> str:
    return _WITHHELD


def _end_words(result: str, needs: str, error: JsonObject | None, held: tuple[str, ...] | None) -> _EndWords:
    """The answer, the need and the error of a run's end masked of ``held``, the secrets Dot holds (item 690). With
    ``held`` ``None`` (the secrets file could not be read, item 3723) each of their words is withheld
    (:data:`_WITHHELD`), for a value of that file could stand in them, and the end is stored all the same: the error
    keeps its ``kind`` and its numbers, which the queue and a retry read, and the ending is still told by the answer
    masked as far as Dot can (:func:`~dotagent.core.text.redact_secrets`), which is not stored."""
    told: str = truncate_tail(redact_known(result, () if held is None else held), _RESULT_CHARS)
    if held is not None:
        masked: JsonValue = None if error is None else redact_json(error, held)
        return _EndWords(result=told, needs=redact_known(needs, held), error=masked, told=told)
    withheld: JsonValue = None if error is None else redact_json_by(error, _withhold)
    kind: JsonValue = None if error is None else error.get("kind")
    if isinstance(withheld, dict) and isinstance(kind, str):
        withheld = {**withheld, "kind": kind}
    return _EndWords(result=_WITHHELD, needs=_WITHHELD if needs else "", error=withheld, told=told)


async def _held_at_end(run_id: str) -> tuple[str, ...] | None:
    """The secrets Dot holds (:func:`~dotagent.secrets.known_secrets`, filled values included), or ``None`` when the
    secrets file cannot be read (permission, a read error, text that is not UTF-8): the end of ``run_id`` is then
    stored with its words withheld (:func:`_end_words`, item 3723), and the log says why by the error's type alone."""
    try:
        return await asyncio.to_thread(known_secrets, filled=True)
    except (OSError, UnicodeError) as exc:
        log.warning("run_end_secrets_unreadable", run_id=run_id, error_type=type(exc).__name__)
        return None


async def _start_side_tasks(runtime: Runtime, run: RunRecord, started: list[asyncio.Task[None]]) -> None:
    """Start the background tasks that accompany ``run`` while it works, recording each in ``started`` as it starts."""
    if tells_first_words(run.source, run.parent_run_id, runtime.assistant.first_words()):
        started.append(asyncio.create_task(tell_first_words(runtime, run)))
    if tells_work_words(run.source, run.parent_run_id, runtime.config.agent.work_words):
        started.append(asyncio.create_task(tell_work_words(runtime, run)))
    if measures_first_text(run.source, run.parent_run_id):
        started.append(asyncio.create_task(record_first_text(runtime.bus, run)))
    if runtime.config.agent.chat_titles and run.source in APP_MESSAGE_SOURCES and run.parent_run_id is None:
        first_title: str = thread_title(run.goal)
        chat: ThreadRecord = await runtime.store.get_thread(run.thread_id)
        if titles_chat(run.source, run.parent_run_id, chat.title, first_title):
            started.append(asyncio.create_task(give_chat_title(runtime, run, first_title)))


def _settles_detached(status: RunStatus, run_id: str, detached: Collection[DetachedHelper]) -> bool:
    """Whether ending ``run_id`` with ``status`` settles its detached helpers first (item 197)."""
    return status != "done" and any(one.parent_run_id == run_id for one in detached)


# Why a run the plan's limit ended does not go on by itself (item 4155), as the owner reads it.
_PLAN_HELD_BACK: str = (
    "Yarım kalan son adım bir şey göndermiş olabilir; iki kez olmasın diye bekliyorum. Kontrol edip sohbetten “Şimdi "
    "sürdür” ile devam ettirebilirsin."
)
_PLAN_UNREADABLE: str = "Sohbetin kaydının bir satırı okunamıyor."
_PLAN_OVERTAKEN: str = "Aynı sohbette başka bir iş çalıştı. Sürdürmek için sohbete yazabilirsin."


def _queue_status(status: RunStatus, cancelled: bool) -> RunStatus:
    """The status a run's queue sees: ``cancelled`` when a stop landed while recording the end, else ``status``."""
    return "cancelled" if cancelled else status


def stricter_approvals(first: ApprovalMode, second: ApprovalMode) -> ApprovalMode:
    """The stricter of two approval modes."""
    return min(first, second, key=APPROVALS_STRICTEST_FIRST.index)


class AgentBounds(FrozenModel):
    """What a run of one of the owner's agents starts with; ``None`` takes the configured one."""

    model: str | None
    effort: Effort | None
    approvals: ApprovalMode | None


def agent_bounds(
    agent: AgentRecord, model: str | None, effort: Effort | None, approvals: ApprovalMode | None
) -> AgentBounds:
    """The model, reasoning level and approvals of a run of ``agent``: what its request or its schedule chose, else
    (reasoning level and approvals) the agent's own, else the configured ones (``None``); an agent has no model of its
    own (item 2734). An approval mode chosen is kept as it is, yolo too: the agent's is the one left open, never the
    stricter of the two (:func:`stricter_approvals` is the delegate's rule)."""
    return AgentBounds(
        model=model,
        effort=effort if effort is not None else agent.effort,
        approvals=approvals if approvals is not None else agent.approvals,
    )


def _offers(info: ModelInfo, effort: Effort) -> bool:
    """Whether the model ``info`` tells of offers the level ``effort``: a model with fewer than two has no choice."""
    return len(info.efforts) >= 2 and effort in info.efforts


def _check_proof(proof: Sequence[ProofCheck], mode: RunMode, ref: ModelRef, max_timeout_s: int) -> None:
    """Refuse proof checks (item 1853) for a run that cannot carry them: not a task, or on a program that ends its turns
    without Dot's loop; and checks whose limit is past ``[shell] max_timeout_s``, which the shell would cut."""
    if not proof:
        return
    refused: str | None = proof_refused(mode, ref.provider) or limit_refused(proof, max_timeout_s)
    if refused is not None:
        raise ConfigError(refused, {"mode": mode, "model": ref.label, "proof": [check.command for check in proof]})


def _check_speed(ref: ModelRef, speed: Speed) -> None:
    """Fast mode is asked only of a model that has it (item 223)."""
    if speed == "fast" and not offers_fast_mode(ref):
        raise ConfigError("the model does not offer fast mode", {"model": ref.label, "speed": speed})


def goal_mode_asked(goal: str, mode: RunMode, goal_mode: bool | None) -> bool | None:
    """The goal mode of a run a person starts: as chosen when they chose (``goal_mode`` given), so turning it off for
    the run stands even when the goal asks it to keep going until it is done (item 3128); when nothing was chosen, on
    for a task or research run whose goal asks that (item 132), on every model, and otherwise the configured default
    (``None``). A delegated run, a resumed run and one that an answer starts do not come here: they keep the goal mode
    they are given."""
    if goal_mode is not None:
        return goal_mode
    return True if mode != "chat" and keep_going_ask(goal) is not None else None


async def _to_its_end[T](work: Coroutine[object, object, T]) -> T:
    """Run ``work`` to its end even when the caller is cancelled meanwhile, and return what it returns or raise what it
    raises: a cancellation that comes meanwhile is dropped, as what it came to stop is over once ``work`` is (a stop of
    a run while its end is being recorded, the code review's O5)."""
    task: asyncio.Task[T] = asyncio.ensure_future(work)
    while True:
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled():
                raise


@dataclass(frozen=True)
class _TaskResultNote:
    """The note that hands a task's result to its chat (item 2759), whether the task read content third parties can
    author, and what its ``steer`` event carries for the pages."""

    text: str
    tainted: bool
    mark: TaskResultMark


@dataclass(frozen=True)
class _HelperNote:
    """The note that tells a run a helper ended, and whether the helper read content third parties can author."""

    text: str
    tainted: bool
    reported: ReportedBack | None = None


@dataclass(frozen=True)
class _CutRun:
    """A run a stop cut off, as the daemon's start reads it to resume it (item 3682): the run, the calls of the step it
    was in, and the newest run of its chat."""

    run: RunRecord
    calls: tuple[InterruptedCall, ...]
    newest_run_id: str | None
    restart_held: bool


@contextmanager
def _decoding(run_id: str) -> Iterator[None]:
    """A row of the record or history of the run ``run_id`` that does not decode is an ``UnreadableRowError``; any other
    failure goes on as it is."""
    try:
        yield
    except (sqlite3.OperationalError, DotError, ValidationError) as error:
        reason: str | None = unreadable_reason(error)
        if reason is None:
            raise
        raise UnreadableRowError(
            "a row of the run's record or history does not decode",
            {"run_id": run_id, "error": reason, "raised": type(error).__name__},
        ) from error


def handle_ended(handle: "RunHandle") -> bool:
    """Whether the run of ``handle`` has ended (its record's end was stored or refused, and its waiters released)."""
    return handle.finished.is_set()


def _emergency_marks(raw: str | None) -> dict[str, float]:
    """The runs the emergency stop asked other processes to end (:data:`EMERGENCY_ASKS_KEY`), with when it asked; what
    does not read as that is no mark."""
    if raw is None:
        return {}
    try:
        marks: object = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(marks, dict):
        return {}
    return {str(run_id): float(at) for run_id, at in marks.items() if isinstance(at, int | float)}


def _marked(raw: str | None, run_ids: Sequence[str], now: float) -> str:
    """``raw``, the marks, with ``run_ids`` marked as asked at ``now``, and the marks that nobody answered for a day
    gone."""
    kept: dict[str, float] = {
        run_id: at for run_id, at in _emergency_marks(raw).items() if now - at < _EMERGENCY_MARK_S
    }
    return json.dumps({**kept, **dict.fromkeys(run_ids, now)})


def _unmarked(raw: str | None, run_ids: Sequence[str]) -> str:
    """``raw``, the marks, without those of ``run_ids``, whose process answered."""
    return json.dumps({run_id: at for run_id, at in _emergency_marks(raw).items() if run_id not in run_ids})


# How long the report of an agent of a group chat waits for the others that work beside it (item 2893), so that the
# reports of agents that end together are told to the lead in one run.
GROUP_REPORT_GRACE_S: float = 2.0


def _watch_error_fields(
    exc: DotError | sqlite3.Error | OSError,
    count_key: str = "",
    remaining: Sized | None = None,
) -> JsonObject:
    """The structured log fields when a step of :meth:`RunManager.watch_commands` fails: the items still waiting when
    the step tracks them, and either ``DotError``'s message and context or the system error's text and class name."""
    fields: JsonObject = {} if remaining is None else {count_key: len(remaining)}
    if isinstance(exc, DotError):
        fields["error"] = exc.message
        fields["context"] = exc.context
    else:
        fields["error"] = str(exc)
        fields["error_type"] = type(exc).__name__
    return fields


async def _watch_step(
    work: Callable[[], Awaitable[int]],
    done_event: str,
    failed_event: str,
    count_key: str,
    remaining: Sized | None = None,
) -> None:
    """Run one check of :meth:`RunManager.watch_commands`: log its non-zero count when it succeeds, or log a store or
    filesystem failure as a warning so the following checks still run."""
    try:
        count: int = await work()
    except (DotError, sqlite3.Error, OSError) as exc:
        log.warning(failed_event, **_watch_error_fields(exc, count_key, remaining))
        return
    if count:
        log.info(done_event, **{count_key: count})


def _enters[**P, R](
    start: Callable[Concatenate["RunManager", P], Coroutine[object, object, R]],
) -> Callable[Concatenate["RunManager", P], Coroutine[object, object, R]]:
    """Mark ``start`` as a place where a start enters the run manager (item 3722): whatever it goes on to start,
    however long its checks take, is held by a stop that comes from here on (:meth:`RunManager._entering`)."""

    @wraps(start)
    async def entered(manager: "RunManager", /, *args: P.args, **kwargs: P.kwargs) -> R:
        with manager._entering(manager._stop_marks()):
            return await start(manager, *args, **kwargs)

    return entered


def _asks_less(reader: ApprovalMode, writer: ApprovalMode) -> bool:
    """Whether a run in ``reader`` asks the owner less than one in ``writer``: a note would have it do unasked what the
    writer asks first."""
    return APPROVALS_STRICTEST_FIRST.index(reader) > APPROVALS_STRICTEST_FIRST.index(writer)


class RunManager:
    """Owns the live runs of one process. At most ``max_concurrent_runs`` execute at the same time (0: any number).

    Runs that other runs wait for (a delegated run, a message to an agent) do not count against that limit: their parent
    holds a place while it waits for them, so a full set of waiting parents would otherwise keep every one of them from
    ever starting.
    """

    def __init__(self, runtime: Runtime) -> None:
        self._runtime: Runtime = runtime
        places: int = runtime.config.agent.max_concurrent_runs
        self._slots: asyncio.Semaphore | None = asyncio.Semaphore(places) if places > 0 else None
        self._handles: dict[str, RunHandle] = {}
        # The hold of each run the owner holds, whose page they may use from the screen (items 470 and 479), and the
        # releases of what their input left pressed, under way.
        self._holds: dict[str, _Hold] = {}
        self._releases: set[asyncio.Task[None]] = set()
        # Threads that a run is being launched on and whose handle is not registered yet.
        self._claimed: set[str] = set()
        # The queued messages the owner said in a call of their iPhone's own, and the runs they started (item 4359). In
        # memory alone: after a restart the call is gone, and such a message starts as a typed one does.
        self._said_on_calls: set[str] = set()
        # The number of the newest stop of each chat stopped whole (:meth:`stop_chat`, item 1984), or of the thread of
        # a run stopped as its tail went (:meth:`stop`), out of the _chat_stop_count stops so far, so that what began
        # before a stop starts nothing after it (item 3722). Captures read the number with _stops_epoch (item 3102):
        # forgetting the numbers moves the epoch, so a capture from before still mismatches.
        self._chat_stops: dict[str, int] = {}
        self._chat_stop_count: int = 0
        self._stops_epoch: int = 0
        # The stops as they were before the Stop that named a message still on its way, by the message's key
        # (:meth:`hold_on_the_way`, item 3918).
        self._stopped_on_the_way: dict[str, StopMarks] = {}
        # The stops as they were where each task that is starting something entered (:meth:`_entering`).
        self._entered: dict[asyncio.Task[object] | None, StopMarks] = {}
        # The launches under way, each set once its run is registered or its start failed (:meth:`shutdown`).
        self._launches: set[asyncio.Event] = set()
        # Runs stopped for a queued message sent now (:meth:`send_queued_now`): their end starts the queue's first
        # message instead of holding the queue.
        self._sent_now: set[str] = set()
        # Runs stored and being launched (:meth:`wait`, :meth:`stop`).
        self._launching: dict[str, _Launching] = {}
        self._stopping: bool = False
        # Active runs the owner's emergency stop is ending (:meth:`emergency_stop`).
        self._emergency: set[str] = set()
        # Active runs that the end of the ``dotx`` command driving them is cutting off (:meth:`cut_off`).
        self._cutting: set[str] = set()
        # How many emergency stops there were: what began before one is held by it (:meth:`_register_run`).
        self._stops: int = 0
        # This process's hold on the runs it drives, taken with its first run (:mod:`dotagent.agent.owners`).
        self._owner: RunOwner | None = None
        # Held while a held note is saved or dismissed, so that each is decided once.
        self._deciding: asyncio.Lock = asyncio.Lock()
        # Held while an approval or a question is decided, so that the answer to a question a run left goes on once; the
        # broker's, which the run's own tools hold as they close or replace a card (item 2720).
        self._answering: asyncio.Lock = runtime.approvals.answering
        # Held while the next message of a chat's queue is started, so that each starts once (:meth:`_drain`).
        self._draining: asyncio.Lock = asyncio.Lock()
        # The ends the store refused, by run id, until they are stored (:meth:`store_left_ends`).
        self._left_ends: dict[str, _LeftEnd] = {}
        self._recovered_ends: list[EventRecord] = []
        # The helpers a run stopped waiting for that still work in this process (item 1351), by helper run id, and
        # those that ended whose report no run has read yet, by chat (:meth:`_tell_helper_reports`).
        self._detached: dict[str, DetachedHelper] = {}
        self._untold: dict[str, list[DetachedHelper]] = {}
        # A report stays in :attr:`_untold` until the moment a run has it, and is taken out with no await in between
        # (:meth:`_hand_helper_reports`), so whoever looks meanwhile finds it (item 3777) and no lock is held while a
        # note is built (item 3796).
        # The reports a run at work was handed, by its id, kept in the store until its end says which of them it read
        # (:meth:`_settle_reports`).
        self._handed: dict[str, list[DetachedHelper]] = {}
        # The kept helpers that another process still drove when the daemon started, by helper run id, told when that
        # run's end is heard (:meth:`_follow_other_end`).
        self._awaited: dict[str, DetachedHelper] = {}
        # The wakes of chats whose helpers' reports wait for the Claude plan's window to reset (item 1669), by chat.
        self._timed_wakes: dict[str, asyncio.Task[None]] = {}
        # Auto-resumes (4066) live in the store, read where needed, never cached: lock, counted drops, arming.
        self._plan_resume_lock: asyncio.Lock = asyncio.Lock()
        self._plan_drops: dict[str, int] = {}
        self._plan_arming: set[str] = set()
        # The stops as they were when this process armed each entry: one since takes it back, written or not.
        self._plan_armed: dict[str, StopMarks] = {}
        # The process groups :meth:`recover` ended for each run, by run id, which the run that goes on from it is told
        # of (item 1670).
        self._stopped_groups: dict[str, list[GroupRecord]] = {}
        # Why each helper the daemon's own end cut off was not resumed at this start (item 1668), until its report is
        # told, by helper run id.
        self._not_resumed: dict[str, str] = {}
        self._followers: set[asyncio.Task[None]] = set()
        # The listenings beside the owner's messages (item 4367), which outlive a run that answers in two seconds.
        self._listening: set[asyncio.Task[None]] = set()
        self._heard: deque[tuple[str, str]] = deque(maxlen=MOST_HEARD)
        # The task runs whose end hands their result to a chat (item 2759), and those whose result is being handed now,
        # by run id: a result is handed once.
        self._task_runs_followed: set[str] = set()
        self._results_handing: set[str] = set()
        # The task of each run of this process, by run id, until it is over: past its recorded end it still tidies up
        # (:meth:`finish_ended`).
        self._drives: dict[str, asyncio.Task[None]] = {}
        # The claims on queued messages the store refused to end (:meth:`_end_claim`), by chat, with the store's way to
        # end each: its message started (``Store.drop_claimed``) or could not (``Store.hold_claimed``); and the holds a
        # stop asked for and the store refused (:meth:`_hold_after_stop`).
        self._left_claims: dict[str, Callable[[str], Awaitable[None]]] = {}
        # The runs the owner was told of past the hop limit, so that a fan-out from one tells them once (item 1741).
        self._hop_told: set[str] = set()
        # The notes the agents of a group chat sent each other and took in, by run (item 2895).
        self._peers: PeerLedger = PeerLedger()
        # The runs at work that other processes (dotx commands) drive, as the relay saw them last
        # (:meth:`relay_elsewhere`).
        self._elsewhere: frozenset[str] = frozenset()
        # The runs of other processes whose end the relay told, and whose chat's queue a store refused to move so far.
        self._unfollowed: set[str] = set()
        # The runs of this process whose end is recorded but whose queue is not followed yet, by run id, with the
        # thread whose queue that end decides (item 3454): while one is here, no other task's end frees that
        # thread's queue from its wait for a free task, as the end still to be followed may hold it for the owner.
        self._ends_to_follow: dict[str, str] = {}
        # Reads the stops and the answers asked of this process's runs through another process, while it has runs.
        self._asks: asyncio.Task[None] | None = None
        # Whether the daemon moves the queues of the chats whose runs this process ends (:meth:`leave_queues`).
        self._leaves_queues: bool = False
        # The ends of the commands in the background are told to their chats from here (item 229).
        runtime.terminals.watch(self)
        # Whether the daemon's next start resumes on its own the runs it cut off: ``[agent] resume``, or what the owner
        # chose since (:meth:`set_resume_mode`).
        self._resume_mode: ResumeMode = runtime.config.agent.resume
        # The work orders the lead hands out (item 907): their attempts are runs of this manager, followed to their end.
        self.desk: WorkDesk = WorkDesk(runtime, self)

    async def recover(self) -> int:
        """Close out what processes that are gone left behind: the runs they left active, the process groups those
        runs had at work (item 1670, :func:`~dotagent.process_groups.stop_orphans`), the approvals of runs no
        longer active, the drafts the daemon was sending (item 314), and their lock files; and hold the queue of each
        chat (:meth:`queue`) whose run the daemon's stop did not cut. The runs of a process that lives (``dotx run``
        in a terminal) go on, with the approvals they wait on. Returns the number of runs cut off,
        not the ends recovered from disk."""
        store: Store = self._runtime.store
        directory: Path = run_owners_dir()
        gone: list[str] = []
        for owner in await store.active_run_owners():
            if owner is not None and not await asyncio.to_thread(owner_alive, directory, owner):
                gone.append(owner)
        # First the ends those processes had decided (item 4086); what is left at work was cut.
        self._recovered_ends.extend(await self._store_kept_ends([None, *gone]))
        interrupted: int = await store.mark_interrupted_runs(gone)
        # The process groups the processes that are gone left at work (item 1670): a shell command, a terminal, a
        # Claude Code program or a code-mode script of a run that no longer works is ended, and named to the run that
        # goes on from it (:meth:`_resumption`). OpenCode's server, no run's own, is ended too.
        working: frozenset[str] = frozenset(run.id for run in await store.working_runs())
        for stopped in await asyncio.to_thread(stop_orphans, working, TERM_GRACE_S):
            self._stopped_groups.setdefault(stopped.run_id, []).append(stopped)
        # A question or a secret's card stays for the owner to answer (item 4382); an approval's step went with its run.
        await self._runtime.approvals.leave_cut_cards()
        for decided in await store.expire_pending_approvals(_EXPIRED_ON_START):
            self._runtime.bus.publish(decided)
        await fail_unsettled_drafts(store, self._runtime.bus)
        await store.forget_stops_of_ended_runs()
        await self._hold_claims_of_gone(directory)
        # A stop of the daemon is not the owner's stop of the chat: a queue whose run the stop cut goes on once that
        # run, continued, ends done (:meth:`_follow_queue`). Any other waits for the owner to resume it: its run
        # failed, was stopped, was cut by a crash, works in a process that lives, or ended done as the daemon stopped.
        for thread_id in await store.queued_threads():
            newest: RunRecord | None = await self._newest_readable_run(thread_id)
            # A clean shutdown leaves the queue to the run that goes on from it. A crash holds it until that
            # resumed run ends done. Anything else waits for the owner (:func:`hold_reason_for_cutoff`).
            reason: str | None = hold_reason_for_cutoff(None if newest is None else cut_off_by(newest))
            # A queue held for a free task of its chat (item 2012) waits for the owner once the daemon has stopped:
            # the tasks it waited on were cut, and `chat_tasks` may have changed since.
            if await store.release_hold(thread_id, "tasks"):
                reason = "owner"
            # A queue the restart fence refused is not held (item 3439): it is drained once what resumes has
            # resumed (:meth:`hold_queues_left_without_a_run`).
            if reason is not None and not await store.restart_drain_marked(thread_id):
                await store.hold_queue(thread_id, reason)
        await asyncio.to_thread(clear_gone_owners, directory)
        return interrupted

    def take_recovered_ends(self) -> list[EventRecord]:
        """The ends restored at this start, once, for the channels that start following after recovery."""
        ends, self._recovered_ends = self._recovered_ends, []
        return ends

    async def close_runs_of_dead_commands(self) -> int:
        """Close the runs that ``dotx`` commands (``run``, ``resume``, ``chat``) left active when they died without
        recording their end (killed, or crashed): failed, with a result that names the command rather than the daemon,
        and ``run_finished`` stored with that end and told to the pages that follow them. Their pending approvals
        expire, and the queue of their chat is held until the owner resumes it: a cut-off end holds it (item 3129).
        The files of the owners that are gone go, those of commands that ended well too. For the daemon, every
        ``COMMAND_CHECK_S`` while it runs; :meth:`recover` closes, when it starts, what any process that is gone left.
        Returns how much it cleared: the runs closed and the queue claims ended (item 4005), so that a start refused
        beside a dead claim alone, with no run to close, is tried again once the claim is gone."""
        store: Store = self._runtime.store
        directory: Path = run_owners_dir()
        gone: list[str] = []
        for owner in await store.active_run_owners():
            # This process holds its own owner's lock: its runs are never taken for a dead command's.
            if owner is not None and not await asyncio.to_thread(owner_alive, directory, owner):
                gone.append(owner)
        held: int = await self._hold_claims_of_gone(directory)
        kept: list[EventRecord] = await self._store_kept_ends(gone)
        closed: list[EventRecord] = await store.close_runs_of(gone, RESULT_COMMAND_DIED) if gone else []
        for finished in closed:
            self._runtime.bus.publish(finished)
        told: list[EventRecord] = [*kept, *closed]
        if told:
            for decided in await store.expire_pending_approvals(_EXPIRED_COMMAND_DIED):
                self._runtime.bus.publish(decided)
        for finished in told:
            await self._follow_other_end(finished.run_id)
        await asyncio.to_thread(clear_gone_owners, directory)
        return len(told) + held

    async def relay_elsewhere(self) -> None:
        """Until cancelled, every ``RELAY_S``, tell this process's followers (the pages of the daemon) what the runs of
        other processes (``dotx`` commands) store, as the events of its own runs are told (:meth:`_relay_once`),
        from the newest event at its start on. A relay that the store or the files of the owners refuse is logged, and
        the next goes on from where it stopped."""
        cursor: int | None = None
        while True:
            try:
                if cursor is None:
                    cursor = await self._runtime.store.last_event_id()
                else:
                    cursor = await self._relay_once(cursor)
            except DotError as exc:
                log.warning("relay_not_done", after=cursor, error=exc.message, context=exc.context)
            except (sqlite3.Error, OSError) as exc:
                log.warning("relay_not_done", after=cursor, error=str(exc), error_type=type(exc).__name__)
            await asyncio.sleep(RELAY_S)

    async def _relay_once(self, after: int) -> int:
        """Publish the events that other processes stored after the event ``after`` (one this process told already
        passes: it stored it for them, as when it closed a dead command's run), keep the runs at work those that live
        drive (:meth:`elsewhere_run_ids`), and move the queue of a chat whose run of theirs ended, as the end of a run
        of this process does (:meth:`_follow_queue`); a move the store refuses is tried again at the next relay.
        Returns the id of the event to go on after."""
        store: Store = self._runtime.store
        mine: str = self._owner_id()
        upto: int = await store.last_event_id()
        # A finished command may already have removed its lock. Its stored events still go out.
        events: list[EventRecord] = await store.events_of_others(mine, after, upto, _RELAY_PAGE) if upto > after else []
        # Before the events go out: a follower that hears one finds its run at work.
        self._elsewhere = await self._working_elsewhere(mine)
        ended: list[str] = []
        for event in events:
            if self._runtime.bus.told(event.id):
                continue
            self._runtime.bus.publish(event)
            if event.kind == "run_finished":
                ended.append(event.run_id)
        self._unfollowed.update(ended)
        for run_id in sorted(self._unfollowed):
            await self._follow_other_end(run_id)
        return events[-1].id if len(events) == _RELAY_PAGE else upto

    async def _follow_other_end(self, run_id: str) -> None:
        """Move the queue of the chat of the run ``run_id``, which another process drove and whose end is stored
        (:meth:`_follow_queue`), and tell the chat that waits for it as a helper's (:meth:`_tell_awaited`). Each run on
        its own: what goes wrong is logged with its id and raises nothing, so the
        runs after it are still followed. A move the store refuses is tried again at the next relay."""
        self._unfollowed.discard(run_id)
        try:
            run: RunRecord = await self._runtime.store.get_run(run_id)
            await self._follow_queue(run, run.status)
            await self._tell_awaited(run_id)
        except NotFoundError:
            # Its chat was deleted meanwhile: no queue is left to move.
            pass
        except (DotError, sqlite3.Error, OSError) as exc:
            self._unfollowed.add(run_id)
            log.warning("queue_not_followed_yet", run_id=run_id, error=str(exc), error_type=type(exc).__name__)
        except Exception:
            log.exception("queue_not_followed", run_id=run_id)

    async def _working_elsewhere(self, mine: str) -> frozenset[str]:
        directory: Path = run_owners_dir()
        if not await asyncio.to_thread(other_owner_lock_exists, directory, mine):
            return frozenset()
        working: list[WorkingRun] = await self._runtime.store.working_runs_of_others(mine)
        alive: set[str] = set()
        for owner in {run.owner for run in working}:
            if await asyncio.to_thread(owner_alive, directory, owner):
                alive.add(owner)
        return frozenset(run.run_id for run in working if run.owner in alive)

    async def watch_commands(self) -> None:
        """Every ``COMMAND_CHECK_S`` until cancelled, store the ends the store refused (:meth:`store_left_ends`),
        close the runs of dead ``dotx`` commands (:meth:`close_runs_of_dead_commands`) and the steps kept for the owner
        past their time (:meth:`lapse_kept`); a check that fails, on the store or on the files of the owners (a read of
        the store fails with sqlite3's own error), is logged and the next one goes on."""
        while True:
            await asyncio.sleep(COMMAND_CHECK_S)
            await self._watch_commands_once()

    async def _watch_commands_once(self) -> None:
        """Run one pass of :meth:`watch_commands` for left ends, left claims, dead commands, and kept steps."""
        await _watch_step(
            self.store_left_ends,
            "left_ends_stored",
            "left_ends_not_stored",
            "runs",
            self._left_ends,
        )
        await _watch_step(
            self.retry_left_claims,
            "left_claims_ended",
            "left_claims_not_ended",
            "claims",
            self._left_claims,
        )
        await _watch_step(
            self.close_runs_of_dead_commands,
            "dead_commands_cleared",
            "dead_commands_not_checked",
            "cleared",
        )
        await _watch_step(
            lambda: self.lapse_kept(time.time()),
            "kept_steps_lapsed",
            "kept_steps_not_lapsed",
            "steps",
        )

    async def _hold_claims_of_gone(self, directory: Path) -> int:
        """End the claims on queued messages (:meth:`Store.claim_queued`) of the processes that are gone, and hold the
        queues of their chats until the owner resumes them. Returns how many claims ended."""
        store: Store = self._runtime.store
        gone: list[str] = [
            owner for owner in await store.claim_owners() if not await asyncio.to_thread(owner_alive, directory, owner)
        ]
        if not gone:
            return 0
        held: int = await store.hold_claims_of(gone)
        log.warning("queue_claims_of_gone_processes_held", claims=held)
        return held

    async def store_left_ends(self) -> int:
        """Store the ends that the store refused when their runs ended (:meth:`_record_end`, :meth:`_end_unstarted`),
        each as it was to be stored then, tell the pages, and move on what follows it: the chat's queue. An end the
        store refuses again waits for the next try; the daemon's next start stores their kept ends before it closes
        the runs whose ends are still left (:meth:`recover`). Returns the number of ends stored."""
        stored: int = 0
        for left in list(self._left_ends.values()):
            # Each end on its own (item 3070): one the store refuses again waits for the next try, and the ends after
            # it are still stored.
            try:
                ended: EventRecord | None = await self._runtime.store.end_run_as(
                    left.run.id, left.status, left.result, left.data, left.reason
                )
            except (DotError, sqlite3.Error, OSError) as exc:
                log.warning(
                    "left_end_not_stored",
                    run_id=left.run.id,
                    status=left.status,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
                continue
            del self._left_ends[left.run.id]
            if ended is not None:
                self._runtime.bus.publish(ended)
            await self._forget_end(left.run.id)
            if ended is None:
                # Closed meanwhile (the daemon's start, a dead command's close): that end was told and followed.
                log.info("run_end_already_recorded", run_id=left.run.id, status=left.status)
                continue
            stored += 1
            if not self._stopping:
                try:
                    await self._follow_queue(left.run, left.status)
                except Exception:
                    log.exception("queue_not_followed", run_id=left.run.id, thread_id=left.run.thread_id)
        return stored

    async def retry_left_claims(self) -> int:
        """End the claims on queued messages the store refused to end (:meth:`_end_claim`), without waiting for another
        run to finish. A claim that ends and leaves the queue free is drained, so a store that refused once and then
        accepts does not leave the chat claimed until some later end. Returns how many claims ended."""
        store: Store = self._runtime.store
        ended: int = 0
        for thread_id, end in list(self._left_claims.items()):
            await end(thread_id)
            self._left_claims.pop(thread_id, None)
            ended += 1
            if await store.queue_held(thread_id) or self._active_on(thread_id) is not None:
                continue
            newest: list[RunRecord] = await store.list_runs(1, thread_id)
            if newest and newest[0].status not in WORKING_STATUSES:
                try:
                    await self._drain(thread_id, newest[0].id)
                except Exception:
                    log.exception("queue_not_followed", thread_id=thread_id)
        return ended

    def active_run_ids(self) -> list[str]:
        return list(self._handles)

    def as_shown[R: (RunRecord, ListedHelper)](self, run: R) -> R:
        """``run`` as a page shows it: ``ending`` when its end is waiting to be stored, even if the row still says it
        works."""
        status: RunStatus = shown_status(run.status, run.id in self._left_ends)
        if status == run.status:
            return run
        return run.model_copy(update={"status": status})

    def as_shown_thread(self, summary: ThreadSummary) -> ThreadSummary:
        """A chat as the sidebar shows it, with :meth:`as_shown` applied to its latest run."""
        status: RunStatus = shown_status(summary.latest_status, summary.latest_run_id in self._left_ends)
        if status == summary.latest_status:
            return summary
        return summary.model_copy(update={"latest_status": status})

    def live_run_in(self, thread_id: str) -> str | None:
        """The run at work in the chat ``thread_id`` in this process, ``None`` when none is (item 907: the lead's chat
        is told what its work orders came to by whichever run of it is at work)."""
        return next(
            (
                handle.run_id
                for handle in self._handles.values()
                if handle.thread_id == thread_id and handle.parent_run_id is None
            ),
            None,
        )

    def main_model(self) -> str:
        """The model a run that names none starts on (:meth:`set_main_model`)."""
        return self._runtime.main_model.current()

    def set_main_model(self, model: str) -> None:
        """Make ``model`` the one a run that names none starts on from now on (item 199); the runs under way keep
        theirs, and so does a chat that has its own (``ChatChoices``)."""
        self._runtime.main_model.choose(model)

    def resume_mode(self) -> ResumeMode:
        """Whether the daemon's next start resumes on its own the runs it cut off (:meth:`set_resume_mode`)."""
        return self._resume_mode

    def set_resume_mode(self, mode: ResumeMode) -> None:
        """Have the daemon's next start resume on its own the runs it cut off (``"safe"``: :meth:`resume_safe`) or
        leave them to the owner (``"off"``), as the config file says once the owner chose (item 231); this start's
        runs were resumed or left as it began."""
        self._resume_mode = mode
        log.info("resume_mode_set", mode=mode)

    def elsewhere_run_ids(self) -> list[str]:
        """The runs at work that other processes drive (``dotx`` commands), as the relay saw them last; none unless this
        process relays them (:meth:`relay_elsewhere`)."""
        return sorted(self._elsewhere)

    @property
    def answers_reach_runs(self) -> bool:
        """Whether the answer to a question a run of this process left reaches it while it works (item 508): in the
        daemon, which steers it into the run; not in a ``dotx`` command, which leaves its chats' queues to the daemon
        (:meth:`leave_queues`) and whose runs the daemon cannot steer."""
        return not self._leaves_queues

    def leave_queues(self) -> None:
        """Leave the queues of the chats whose runs this process ends to the daemon, which moves each as it sees the
        end (:meth:`relay_elsewhere`): a ``dotx`` command ends with its run, and a queued message started there would
        be cut off with it. Until a daemon runs, such a queue waits; the daemon holds it when it starts
        (:meth:`recover`). Nor does such a process tell a chat of a command in the background: the command would end
        with the process, so it opens none (item 229)."""
        self._leaves_queues = True
        self._runtime.terminals.unwatch(self)

    @contextmanager
    def deleting_threads(self, thread_ids: Collection[str]) -> Iterator[None]:
        """Keep new runs off ``thread_ids`` while they are deleted. A thread with a run under way or about to start
        stops it: ``RunConflict`` names them, and nothing is held. The check and the claim have no await between
        them, as in :meth:`_claim_thread`."""
        wanted: set[str] = set(thread_ids)
        busy: list[str] = sorted(
            thread_id
            for thread_id in wanted
            if thread_id in self._claimed or any(handle.thread_id == thread_id for handle in self._handles.values())
        )
        if busy:
            named: list[JsonValue] = list(busy)
            runs: list[JsonValue] = list(
                sorted(handle.run_id for handle in self._handles.values() if handle.thread_id in wanted)
            )
            raise RunConflict("chats with a run under way cannot be deleted", {"thread_ids": named, "run_ids": runs})
        self._claimed.update(wanted)
        try:
            yield
        finally:
            self._claimed.difference_update(wanted)

    async def start(
        self,
        goal: str,
        mode: RunMode,
        model: str | None,
        thread_id: str | None,
        source: str,
        parent_run_id: str | None,
        effort: Effort | None,
        speed: Speed,
        once: OneMessage | None,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        files: tuple[StoredAttachment, ...],
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> RunRecord:
        """Queue a run. ``model``, ``effort``, ``approvals`` and ``goal_mode`` fall back to the configured ones when
        ``None``; ``files`` are the attachments that come with the goal; ``once`` is a choice for this message only
        (item 251), whose level the run asks for instead of ``effort``, which its chat keeps.

        An ``effort`` that is given has to be one of the levels the model offers, and ``speed`` can be ``fast`` only
        for a model with fast mode (item 223). ``goal_mode`` is for task and research runs: asking for it on a chat is
        refused, and the configured default does not apply to a chat. A task or research run whose goal asks it to
        keep going until it is done runs in goal mode when none was chosen; an explicit off stands (see
        :func:`goal_mode_asked`, item 3128).
        """
        return await self.start_picked(
            goal,
            mode,
            model,
            thread_id,
            source,
            parent_run_id,
            effort,
            speed,
            once,
            approvals,
            goal_mode,
            files,
            NO_PICKS,
            owner_words=message_words(goal, source),
            sent_claim=sent_claim,
            mode_audit=mode_audit,
        )

    @_enters
    async def start_picked(
        self,
        goal: str,
        mode: RunMode,
        model: str | None,
        thread_id: str | None,
        source: str,
        parent_run_id: str | None,
        effort: Effort | None,
        speed: Speed,
        once: OneMessage | None,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        files: tuple[StoredAttachment, ...],
        picks: RunPicks,
        *,
        owner_words: tuple[OwnerWord, ...],
        model_text: str | None = None,
        resumed: Resumption | None = None,
        handed_from: str | None = None,
        proof: tuple[ProofCheck, ...] = (),
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
        tainted: bool = False,
        on_call: bool = False,
    ) -> RunRecord:
        """Queue a run as :meth:`start` does, with what the owner picked in the composer for its message (item 318),
        which are refused unless the run can start with them (:meth:`_check_picks`). ``owner_words`` are what its start
        carries of the owner's words (item 2611): their message (:func:`_message_words`), or for a run started again
        from an earlier one, that run's recorded words, never its goal. ``model_text`` is the first
        message when it is not the goal (a handoff note in front of the owner's words); ``resumed`` carries the plan
        of the run it goes on from; ``proof`` are the checks the owner holds its finish to (item 1853), refused for a
        run that cannot carry them (:func:`~dotagent.agent.proof.proof_refused`). A run that names no model starts on
        the main model. ``tainted`` starts the run untrusted (:attr:`RunOpening.tainted`): what it reads, a photo the
        owner showed Dot among it (item 2844), may carry words no one the owner trusts wrote. ``on_call`` puts
        :data:`ON_A_CALL` under the message (item 4359)."""
        ref: ModelRef = parse_model_ref(model if model is not None else self.main_model())
        taken_plan: TakenPlan | None = None
        if model_text is None:
            # The owner's message is told how the chat's newest run ended, in front of their words (items 2278, 4063).
            said: tuple[str, TakenPlan | None, str] | None = await self._said_after_end(
                thread_id, source, parent_run_id
            )
            if said is not None:
                model_text, taken_plan, handed_from = f"{said[0]}\n\n{goal}", said[1], said[2]
        first: str = goal if model_text is None else model_text
        _check_proof(proof, mode, ref, self._runtime.config.shell.max_timeout_s)
        await self.check_model_answers(ref)
        _check_speed(ref, speed)
        if effort is not None:
            await self._check_effort(ref, effort)
        await self._check_once(ref, once)
        run, _ = await self._launch(
            goal,
            mode,
            model,
            thread_id,
            source,
            parent_run_id,
            effort,
            speed,
            approvals,
            goal_mode_asked(goal, mode, goal_mode),
            RunOpening(
                text=f"{first}\n\n{ON_A_CALL}" if on_call else first,
                files=files,
                resumed=resumed,
                once=once,
                carried=(),
                picks=picks,
                owner_words=owner_words,
                proof=proof,
                taken_plan=taken_plan,
                handed_from=handed_from,
                mode_audit=mode_audit,
                tainted=tainted,
            ),
            None,
            sent_claim=sent_claim,
        )
        if on_call:
            self._said_on_calls.add(run.id)
        return run

    async def start_firing(
        self,
        goal: str,
        opening: str,
        mode: RunMode,
        model: str | None,
        thread_id: str,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        carried: tuple[str, ...],
        owner_words: tuple[OwnerWord, ...],
        skills: tuple[str, ...] = (),
        from_outside: bool = False,
        *,
        spoken: bool,
        wait_noted: bool,
    ) -> RunRecord:
        """Queue the run of a schedule's firing in the chat ``thread_id`` (item 257). ``goal`` is the schedule's, which
        the run keeps and its chat shows; ``owner_words`` are what its reviewer takes as the owner's words from it
        (item 2611, :func:`dotagent.scheduler.runner.firing_words`): the goal of a schedule the owner made, the owner's
        words of the run that made one, never that run's wording;
        ``opening`` is its first message to the model: the goal, after the note of a late start and the digest of the
        schedule's earlier runs (``scheduler/history.py``). ``carried`` are the earlier runs whose words the run reads,
        in the digest or in its chat: it starts tainted when one of them ended so. Goal mode is asked by the goal
        alone; fast mode only of a model that has it (item 291). ``skills`` are the schedule's (item 666): the run
        starts with them as with a message's picks of skills. ``from_outside``: the schedule was made by a run that read
        content third parties can author, so the run starts tainted. ``spoken``: a run started by voice made the
        schedule, so the run asks as one did (item 2652). ``wait_noted``: ``opening`` begins with the note that an
        earlier run waits on the owner (item 1952). The rest is as for :meth:`start`."""
        return await self._launch_firing(
            goal,
            opening,
            mode,
            model,
            thread_id,
            effort,
            speed,
            approvals,
            goal_mode,
            carried,
            None,
            owner_words,
            skills,
            from_outside,
            spoken,
            wait_noted,
        )

    async def start_firing_for_agent(
        self,
        agent: AgentRecord,
        goal: str,
        opening: str,
        mode: RunMode,
        model: str | None,
        thread_id: str,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        carried: tuple[str, ...],
        owner_words: tuple[OwnerWord, ...],
        skills: tuple[str, ...] = (),
        from_outside: bool = False,
        *,
        spoken: bool,
        wait_noted: bool,
    ) -> RunRecord:
        """Queue the run of the firing of a schedule of ``agent`` (item 462), as :meth:`start_firing` queues one of
        Dot's, within the agent's bounds (:func:`agent_bounds`): the schedule's own model, else the configured one;
        the schedule's own reasoning level and approvals, else the agent's, else the configured ones. The run carries
        the agent's id, so its loop adds the agent's instructions to the prompt and keeps to its tools, as for
        :meth:`start_for_agent`."""
        bounds: AgentBounds = agent_bounds(agent, model, effort, approvals)
        return await self._launch_firing(
            goal,
            opening,
            mode,
            bounds.model,
            thread_id,
            bounds.effort,
            speed,
            bounds.approvals,
            goal_mode,
            carried,
            agent.id,
            owner_words,
            skills,
            from_outside,
            spoken,
            wait_noted,
        )

    @_enters
    async def _launch_firing(
        self,
        goal: str,
        opening: str,
        mode: RunMode,
        model: str | None,
        thread_id: str,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        carried: tuple[str, ...],
        agent_id: str | None,
        owner_words: tuple[OwnerWord, ...],
        skills: tuple[str, ...],
        from_outside: bool,
        spoken: bool,
        wait_noted: bool,
    ) -> RunRecord:
        """The run of a schedule's firing, of Dot (``agent_id`` None) or of one of the owner's agents, with the skills
        of the schedule picked for it, carrying ``owner_words`` (item 2611)."""
        picks: RunPicks = NO_PICKS if not skills else RunPicks(plugins=(), skills=skills, plan_first=False)
        ref: ModelRef = parse_model_ref(model if model is not None else self.main_model())
        _check_speed(ref, speed)
        if effort is not None:
            effort = await self._firing_effort(ref, effort)
        run, _ = await self._launch(
            goal,
            mode,
            model,
            thread_id,
            SCHEDULE_SOURCE,
            None,
            effort,
            speed,
            approvals,
            goal_mode_asked(goal, mode, goal_mode),
            RunOpening(
                text=opening,
                files=(),
                resumed=None,
                once=None,
                carried=carried,
                picks=picks,
                owner_words=owner_words,
                tainted=from_outside,
                spoken=spoken,
                wait_noted=wait_noted,
            ),
            agent_id,
        )
        return run

    async def start_command_firing(
        self,
        goal: str,
        thread_id: str,
        approvals: ApprovalMode | None,
        carried: tuple[str, ...],
        from_outside: bool,
        agent_id: str | None,
        command: ScheduleCommand,
        owner_words: tuple[OwnerWord, ...],
        spoken: bool,
    ) -> RunRecord:
        """Queue the run of a command schedule's firing in the chat ``thread_id`` (item 2323): a task run of the
        command provider, which runs ``command`` through its ``shell`` tool and asks no model
        (:func:`dotagent.agent.command_run.run_command_firing`), with the schedule's ``approvals`` (``None``: the
        configured ones), as Dot or as the agent ``agent_id``. ``goal`` is the schedule's, which says what runs; the
        rest, ``owner_words`` and ``spoken`` among it, is as for :meth:`start_firing`."""
        run, _ = await self._launch(
            goal,
            "task",
            COMMAND_MODEL,
            thread_id,
            SCHEDULE_SOURCE,
            None,
            None,
            "standard",
            approvals,
            False,
            RunOpening(
                text=goal,
                files=(),
                resumed=None,
                once=None,
                carried=carried,
                picks=NO_PICKS,
                owner_words=owner_words,
                tainted=from_outside,
                command=command,
                spoken=spoken,
            ),
            agent_id,
        )
        return run

    async def start_alert(self, goal: str, opening: str, thread_id: str) -> RunRecord:
        """Queue the run a watcher starts for an item that came in (item 571), in the chat ``thread_id``. ``goal`` is
        the owner's own words, which the run keeps, its reviewer takes as the owner's instruction and its chat shows;
        ``opening`` is its first message to the model: the item, fenced, with where it came from, and the goal. The
        run is a task, nobody watches it (the source :data:`WATCHER_SOURCE`, which asks no question of anyone), it
        takes the configured model and approvals, and it starts tainted: the item was written by a third party, so
        what reaches other people or lasts asks first."""
        run, _ = await self._launch(
            goal,
            "task",
            None,
            thread_id,
            WATCHER_SOURCE,
            None,
            None,
            "standard",
            None,
            None,
            RunOpening(
                text=opening,
                files=(),
                resumed=None,
                once=None,
                carried=(),
                picks=NO_PICKS,
                owner_words=typed_words(goal),
                tainted=True,
            ),
            None,
        )
        return run

    @_enters
    async def start_wake(self, goal: str, opening: str, wake: WatcherWake) -> RunRecord:
        """Queue the one run of a watcher a run set (item 4491), in the chat that set it, as that chat's next follow-up
        would have started then: its mode, model, level, speed, approvals and goal mode, as its agent, within the
        agent's bounds. ``goal`` is the watcher's, the wording of the run that set it: what the run takes as the owner's
        words is what that run held (``wake.made_by_run``), never the goal, and the goal only once the owner wrote it
        anew. ``opening`` is its first message: the item, fenced, and the goal. Nobody watches it
        (:data:`WATCHER_SOURCE`) and it starts tainted: a third party wrote the item. Fast mode or a level the model no
        longer has is not asked for, so a wait of days still wakes. A chat at work refuses it (:class:`RunConflict`)."""
        made: RunMade | None = wake.made_by_run
        model: str | None = wake.model
        effort: Effort | None = wake.effort
        approvals: ApprovalMode | None = wake.approvals
        if wake.agent_id is not None:
            agent: AgentRecord = await self._runtime.store.get_agent(wake.agent_id)
            bounds: AgentBounds = agent_bounds(agent, model, effort, approvals)
            model, effort, approvals = bounds.model, bounds.effort, bounds.approvals
        ref: ModelRef = parse_model_ref(model if model is not None else self.main_model())
        speed: Speed = "fast" if wake.speed == "fast" and offers_fast_mode(ref) else "standard"
        if effort is not None:
            effort = await self._firing_effort(ref, effort)
        run, _ = await self._launch(
            goal,
            wake.mode,
            model,
            wake.thread_id,
            WATCHER_SOURCE,
            None,
            effort,
            speed,
            approvals,
            goal_mode_asked(goal, wake.mode, wake.goal_mode),
            RunOpening(
                text=opening,
                files=(),
                resumed=None,
                once=None,
                carried=(),
                picks=NO_PICKS,
                owner_words=typed_words(goal) if made is None else made.owner_words,
                tainted=True,
                spoken=made is not None and made.spoken,
            ),
            wake.agent_id,
        )
        return run

    @_enters
    async def start_own(
        self,
        goal: str,
        opening: str,
        mode: RunMode,
        thread_id: str,
        tainted: bool,
        origin_run_id: str | None = None,
    ) -> RunRecord:
        """Queue a run Dot starts on its own initiative (item 715), in the chat ``thread_id``: ``goal`` is Dot's words,
        which the chat shows and no reviewer takes as the owner's instruction (:meth:`_instructions_for` gives none),
        and ``opening`` its first message to the model. Nobody watches it (:data:`INITIATIVE_SOURCE`); it takes the
        main model and ``[initiative] approvals`` (``yolo`` by default, item 756); it starts tainted when what it
        was given came from a run that had read content third parties can author (``tainted``). ``origin_run_id``
        is the run that put the thing it does on Dot's list (item 1741): the run is one hand-off further than it, and
        ``None`` for a run that no run led to, the look for work and a thing the owner or the review put there."""
        origin: RunRecord | None = None
        if origin_run_id is not None:
            try:
                origin = await self._runtime.store.get_run(origin_run_id)
            except NotFoundError:
                # The run that put the thing on the list was deleted with its chat, which ends the chain of hand-offs.
                log.info("hop_origin_deleted", origin_run_id=origin_run_id)
        run, _ = await self._launch(
            goal,
            mode,
            None,
            thread_id,
            INITIATIVE_SOURCE,
            None,
            None,
            "standard",
            self._runtime.config.initiative.approvals,
            None,
            RunOpening(
                text=opening,
                files=(),
                resumed=None,
                once=None,
                # A chat it goes on in (item 952) gives its words to the run: it starts as tainted as its last run
                # ended.
                carried=tuple(run.id for run in await self._runtime.store.list_runs(1, thread_id)),
                picks=NO_PICKS,
                owner_words=(),
                tainted=tainted,
                hops=0 if origin is None else origin.hops + 1,
                # No question card: the initiative tells the owner of a thing let go by the limit (item 1741).
                from_run_id=None,
            ),
            None,
        )
        return run

    @_enters
    async def hand_reply(self, from_run_id: str, thread_id: str, goal: str, opening: str) -> RunRecord:
        """Start a run in the chat ``thread_id`` for a reply to a mail that chat sent (item 926), with the model and the
        approval mode of the chat's newest run: ``goal`` is Dot's words, ``opening`` what the run reads first (where the
        reply came from and what the run that found it said of it). It starts untrusted, whatever its finder read, as a
        watcher's run does: a third party's mail set it off, and its finder may have read it by a way that marks
        nothing, a command's output (the third pre-push review of item 926). Nobody watches it
        (:data:`REPLY_SOURCE`): in the owner's chat the main model judges what it would send.

        Only an acting run (no research run, item 2537) of a schedule's or a watcher's that works now, and is no run of
        Dot's own initiative, may hand one (``from_run_id``): what the new run sends is judged as the owner's chat's,
        so a run whose messages ask the owner in every mode (item 850) would hand one there to send without asking (the
        pre-push review of item 926).
        Raises :class:`PolicyDenied` for any other run, :class:`RunConflict` while a run works in the chat; the reply
        is handed again later."""
        handle: RunHandle | None = self._handles.get(from_run_id)
        finder: RunRecord = await self._runtime.store.get_run(from_run_id)
        if (
            handle is None
            or handle.gate.owners_word
            or finder.source not in (SCHEDULE_SOURCE, WATCHER_SOURCE)
            or finder.mode == "research"
        ):
            raise PolicyDenied(
                "only an acting run of a schedule or a watcher of the owner's hands a reply to another chat; a "
                "research run only observes; deal with it here",
                {"run_id": from_run_id, "source": finder.source, "thread_id": thread_id},
            )
        newest: list[RunRecord] = await self._runtime.store.list_runs(1, thread_id)
        if newest and newest[0].status in WORKING_STATUSES:
            raise RunConflict(
                "a run works in that chat now; hand the reply later", {"thread_id": thread_id, "run_id": newest[0].id}
            )
        last: RunRecord | None = newest[0] if newest else None
        # The answer to a mail a spoken task sent asks as that task did (item 2652, the security review): the chat's
        # newest run is the one it goes on from.
        spoken: bool = last is not None and await self._marked_spoken(last.id)
        run, _ = await self._launch(
            goal,
            "task",
            None if last is None else last.model,
            thread_id,
            REPLY_SOURCE,
            None,
            None,
            "standard",
            None if last is None else last.approvals,
            None,
            RunOpening(
                text=opening,
                files=(),
                resumed=None,
                once=None,
                carried=(),
                picks=NO_PICKS,
                owner_words=(),
                tainted=True,
                spoken=spoken,
            ),
            None if last is None else last.agent_id,
        )
        return run

    async def keep_notice(self, thread_id: str, goal: str, text: str) -> RunRecord:
        """Keep a line in the chat ``thread_id`` that no model wrote (item 571, the tells of the watchers): a run of
        the source :data:`NOTICE_SOURCE`, in chat mode, stored as it ends done, whose ``goal`` is Dot's own words and
        whose result is ``text``. Its ``goal`` holds nothing a third party wrote, since a later run in the chat takes
        the goals of the chat's runs as what the owner told it; ``text`` may, so the run is marked tainted. Its end is
        not published, as the end of a run is, for the push and the desktop would tell it a second time: what keeps
        the line tells it once. Its start is, after it ended, so that the pages list it. Raises :class:`RunConflict`
        while a run works in the chat: one of another process, which the store refuses, and one of this process,
        claimed, at work or with its end still to be stored, which the claim every start takes refuses (item 2522)."""
        self._claim_thread(thread_id)
        try:
            return await self._keep_notice(thread_id, goal, text)
        finally:
            self._claimed.discard(thread_id)

    async def _keep_notice(self, thread_id: str, goal: str, text: str) -> RunRecord:
        """:meth:`keep_notice` under the chat's claim. A run stored whose event or end then fails (the store refuses it,
        or the call is cancelled) is ended as a start that failed is (:meth:`_end_unstarted`), so that it does not stand
        at work in the chat."""
        runtime: Runtime = self._runtime
        model: str = self.main_model()
        approvals: ApprovalMode = runtime.config.policy.approvals

        async def stored() -> RunRecord:
            return await runtime.store.create_run(
                thread_id,
                goal,
                "chat",
                model,
                None,
                NOTICE_SOURCE,
                runtime.config.models.effort,
                "standard",
                None,
                approvals,
                False,
                None,
                self._owner_id(),
            )

        run: RunRecord = await self._stored_run(stored)
        # Until its end is stored, any fault or cancel ends it as a start that failed, as :meth:`_register_run` does.
        ended: bool = False
        try:
            queued: EventRecord = await runtime.store.add_event(
                run.id,
                "run_queued",
                {
                    "goal": goal,
                    "thread_id": run.thread_id,
                    "mode": "chat",
                    "model": model,
                    "effort": runtime.config.models.effort,
                    "speed": "standard",
                    "approvals": approvals,
                    "goal_mode": False,
                    "parent_run_id": None,
                    "agent_id": None,
                    "tainted": True,
                    "models": {"steps": model},
                },
            )
            await runtime.store.end_run(run.id, "done", text, {"status": "done", "result": text, "needs": ""})
            ended = True
        finally:
            if not ended:
                await uncancelled(self._end_unstarted(run))
        runtime.bus.publish(queued)
        return await runtime.store.get_run(run.id)

    async def open_spoken(self, thread_id: str, words: str) -> RunRecord:
        """Open a run that no model works (item 2883): the owner's spoken line in a Talk call, stored as a running run
        of the source :data:`VOICE_SOURCE`, in chat mode, so that the chat shows it as it shows a typed message and the
        words Dot says in answer stream into it as a model's do (``delta`` events, :meth:`end_spoken`'s result at the
        end). Its ``goal`` is what the owner has said so far (:meth:`Store.set_run_goal` keeps it as it grows). It
        holds the chat as any run does, and is ended by :meth:`end_spoken` before a task starts in the chat. Raises
        :class:`RunConflict` while a run works in the chat. The words are the owner's, and nothing the run holds goes
        to a model: the chat's history for its model is left as it is."""
        self._claim_thread(thread_id)
        try:
            return await self._open_spoken(thread_id, words)
        except BaseException:
            self._claimed.discard(thread_id)
            raise

    async def _open_spoken(self, thread_id: str, words: str) -> RunRecord:
        runtime: Runtime = self._runtime
        model: str = self.main_model()
        approvals: ApprovalMode = runtime.config.policy.approvals

        async def stored() -> RunRecord:
            return await runtime.store.create_run(
                thread_id,
                words,
                "chat",
                model,
                None,
                VOICE_SOURCE,
                runtime.config.models.effort,
                "standard",
                None,
                approvals,
                False,
                None,
                self._owner_id(),
            )

        run: RunRecord = await self._stored_run(stored)
        opened: bool = False
        try:
            await runtime.bus.emit(
                run.id,
                "run_queued",
                {
                    "goal": words,
                    "thread_id": run.thread_id,
                    "mode": "chat",
                    "model": model,
                    "effort": runtime.config.models.effort,
                    "speed": "standard",
                    "approvals": approvals,
                    "goal_mode": False,
                    "parent_run_id": None,
                    "agent_id": None,
                    "tainted": False,
                    "models": {"steps": model},
                },
                True,
            )
            if not await runtime.store.set_run_status(run.id, "running"):
                raise RunAlreadyEnded("the run ended before it started", {"run_id": run.id})
            await runtime.bus.emit(
                run.id, "run_started", {"model": model, "parent_run_id": None, "thread_id": run.thread_id}, True
            )
            opened = True
        finally:
            if not opened:
                await uncancelled(self._end_unstarted(run))
        return run

    async def end_spoken(self, run: RunRecord, said: str) -> None:
        """End the run :meth:`open_spoken` opened, done, with ``said`` (what Dot said, maybe nothing) as its result, and
        free its chat, which moves the chat's queue on. An end the store refuses is logged and left to
        :meth:`store_left_ends`, as any run's is."""
        data: JsonObject = {"status": "done", "result": said, "needs": ""}
        try:
            try:
                ended: EventRecord | None = await self._runtime.store.end_run(run.id, "done", said, data)
            except DotError as exc:
                log.error("run_end_not_recorded", run_id=run.id, status="done", error=exc.message, context=exc.context)
                self._left_ends[run.id] = _LeftEnd(
                    run=run,
                    status="done",
                    result=said,
                    needs="",
                    data={**data, "end_reason": classify_ending("done", said)},
                    reason=classify_ending("done", said),
                )
                return
            if ended is not None:
                self._runtime.bus.publish(ended)
        finally:
            self._claimed.discard(run.thread_id)
        # A message sent in the chat while the spoken run held it waits in the chat's queue, as behind any run.
        try:
            await self._follow_queue(run, "done")
        except Exception:
            log.exception("queue_not_followed", run_id=run.id, thread_id=run.thread_id)

    @_enters
    async def start_for_agent(
        self,
        agent: AgentRecord,
        goal: str,
        mode: RunMode,
        model: str | None,
        thread_id: str | None,
        source: str,
        effort: Effort | None,
        speed: Speed,
        once: OneMessage | None,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        files: tuple[StoredAttachment, ...],
        picks: RunPicks,
        *,
        model_text: str | None = None,
        resumed: Resumption | None = None,
        handed_from: str | None = None,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> RunRecord:
        """Queue a run of ``agent`` (item 86): what the request leaves out, the agent's own bounds fill in (its
        effort and approvals, :func:`agent_bounds`), and what the agent leaves out, the configured ones; the run carries
        the agent's id and the loop adds its instructions to the prompt and keeps its tools. Goal mode, ``once`` and
        ``picks`` are as for :meth:`start_picked`: a server the agent's bounds leave out is refused."""
        bounds: AgentBounds = agent_bounds(agent, model, effort, approvals)
        agent_ref: ModelRef = parse_model_ref(bounds.model if bounds.model is not None else self.main_model())
        taken_plan: TakenPlan | None = None
        if model_text is None:
            # As for a chat with Dot: the owner's message is told how the chat's newest run ended.
            said: tuple[str, TakenPlan | None, str] | None = await self._said_after_end(thread_id, source, None)
            if said is not None:
                model_text, taken_plan, handed_from = f"{said[0]}\n\n{goal}", said[1], said[2]
        await self.check_model_answers(agent_ref)
        _check_speed(agent_ref, speed)
        if bounds.effort is not None:
            await self._check_effort(agent_ref, bounds.effort)
        await self._check_once(agent_ref, once)
        run, _ = await self._launch(
            goal,
            mode,
            bounds.model,
            thread_id,
            source,
            None,
            bounds.effort,
            speed,
            bounds.approvals,
            goal_mode_asked(goal, mode, goal_mode),
            RunOpening(
                text=goal if model_text is None else model_text,
                files=files,
                resumed=resumed,
                once=once,
                carried=(),
                picks=picks,
                owner_words=message_words(goal, source),
                taken_plan=taken_plan,
                handed_from=handed_from,
                mode_audit=mode_audit,
            ),
            agent.id,
            sent_claim=sent_claim,
        )
        # The chat the owner first messaged the agent in is the agent's own from then on: a message there goes to it
        # without the page saying so, and it stays the agent's home chat though a newer chat exists.
        await self._after_delivery(
            self._runtime.store.bind_thread_agent(run.thread_id, agent.id), run.thread_id, run.id
        )
        return run

    @_enters
    async def start_for_team(
        self,
        team: TeamRecord,
        goal: str,
        mode: RunMode,
        model: str | None,
        source: str,
        effort: Effort | None,
        speed: Speed,
        once: OneMessage | None,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        files: tuple[StoredAttachment, ...],
        picks: RunPicks,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> RunRecord:
        """Queue the first run of a new chat with ``team`` (item 610): a run of Dot's, with Dot's tools and bounds, in a
        thread of the team. Every run of that thread, whoever starts it, leads the team (the loop reads the thread's
        team as it starts), so a follow-up, a queued message, a resumed run and a firing of the chat's loop are told
        the team too. A team with no agent left takes no message. The rest is as for :meth:`start_picked`."""
        if not team.agents:
            raise InvalidValueError(
                "the team has no agent now: add one to it before you message it", {"team_id": team.id}
            )
        ref: ModelRef = parse_model_ref(model if model is not None else self.main_model())
        await self.check_model_answers(ref)
        _check_speed(ref, speed)
        if effort is not None:
            await self._check_effort(ref, effort)
        await self._check_once(ref, once)
        run, _ = await self._launch(
            goal,
            mode,
            model,
            None,
            source,
            None,
            effort,
            speed,
            approvals,
            goal_mode_asked(goal, mode, goal_mode),
            RunOpening(
                text=goal,
                files=files,
                resumed=None,
                once=once,
                carried=(),
                picks=picks,
                owner_words=message_words(goal, source),
                mode_audit=mode_audit,
            ),
            None,
            team.id,
            sent_claim=sent_claim,
        )
        return run

    @_enters
    async def delegate(
        self,
        parent_run_id: str,
        goal: str,
        mode: RunMode,
        model: str | None,
        agent_id: str | None,
        thread_id: str | None,
        opening: str | None = None,
        on_start: Callable[[str], None] | None = None,
        tainted: bool = False,
        *,
        detachable: bool = False,
        wait: bool = True,
        plan_step: int | None = None,
    ) -> DelegateOutcome:
        """Run ``goal`` as a run of its own. Unless a model is chosen for the part, use the
        parent's current model, including a standby it switched to. Wait until the part ends.

        With ``detachable`` (item 1351, the delegate tool) the wait ends early when a message reaches the parent's
        inbox, which asks its run to give way as a model call does (:meth:`RunInbox.asks`): the helper is not stopped,
        the outcome comes back ``detached`` with the helper's record as it stands, and the helper's report reaches the
        parent's chat when it ends (:meth:`_follow_helper`). ``wait`` false gives the wait up at once. ``plan_step`` is
        the step the parent named for it, which that report does not close. A ``dotx`` command (:meth:`leave_queues`)
        waits as it always did: it ends with its run, and a helper left behind would end with it unreported.

        The delegated run starts as untrusted as its parent is, can do no more than its parent (a research run only
        delegates research) and cannot delegate again. It answers the policy's questions the way its parent does and
        takes the parent's instructions as its own; the parent checks its result, so goal mode is not applied to it
        again. It is stopped when the waiting caller is cancelled because the parent was stopped or has ended, and the
        cancellation goes on once its end is stored, so that the end of a run is stored after the ends of the runs it
        delegated (item 197); when only the call was cut, a detachable one works on (:meth:`_after_cut`). A run of one
        of the owner's agents delegates helpers that carry its id and are bound as it is (item 553). With ``agent_id``
        (item 87, a message to an agent) the run is the agent's: its source is ``team``, it carries the agent's id, the
        agent's own effort bounds it where the agent names it. Otherwise the helper runs on the model chosen
        for the part, else the parent's, and inherits the parent's effort. It
        answers the policy's questions the stricter way of the agent's and the parent's (item 135). A delegated run
        whose end the store could not record is a ``StoreError``, not an outcome: what the store holds of it is how it
        was while it worked. ``tainted`` starts it untrusted whatever its parent is: its goal quotes words that came of
        content third parties can author (item 907: a work order's brief and the answer sent back).
        """
        parent: RunRecord = await self._runtime.store.get_run(parent_run_id)
        agent: AgentRecord | None = None if agent_id is None else await self._runtime.store.get_agent(agent_id)
        if parent.parent_run_id is not None:
            raise RunConflict(
                "a delegated run cannot delegate further", {"run_id": parent.id, "parent_run_id": parent.parent_run_id}
            )
        if parent.mode == "research" and mode != "research":
            raise RunConflict("a research run can only delegate research", {"run_id": parent.id, "mode": mode})
        # The helper of an agent's run is bound as the agent is (item 553): it carries the agent's id, so its tools are
        # the ones the agent is bound to and its prompt holds the agent's instructions, though its source, its model
        # and its approvals stay a delegation's. With ``agent_id`` (a message to an agent) the run is that agent's.
        helper_of: str | None = parent.agent_id if agent_id is None else agent_id
        # A run starts in a chat of its own (``thread_id`` ``None``: a helper's, or an agent's fresh job, item 2718) or
        # goes on in the chat of an earlier piece of the agent's work, which the caller names: only a return of the
        # same work order does (:meth:`WorkDesk.review`). It reads that chat's history and starts as tainted as the
        # chat's last run ended (item 952).
        if thread_id is not None and agent is None:
            raise InvalidValueError("only the work of an agent goes on in a chat", {"thread_id": thread_id})
        carried: tuple[str, ...] = (
            () if thread_id is None else tuple(run.id for run in await self._runtime.store.list_runs(1, thread_id))
        )
        self._refuse_unroomed_launch(parent, detachable, wait)
        _, handle = await self._launch_helper(
            goal, mode, model, parent, agent, helper_of, thread_id, opening, tainted, carried
        )
        # Who started it hears the run's id at once (item 902): a work order's attempt waits on it.
        if on_start is not None:
            on_start(handle.run_id)
        released: bool = False
        try:
            released = (
                detachable and not self._leaves_queues and await self._released_before_end(handle, parent_run_id, wait)
            )
            if not released:
                await handle.finished.wait()
        except asyncio.CancelledError:
            await uncancelled(
                self._after_cut(handle, parent, agent, plan_step) if detachable else self._stop_and_wait(handle)
            )
            raise
        if released:
            return await self._detach(handle, parent, plan_step, not wait)
        child: RunRecord = await self._runtime.store.get_run(handle.run_id)
        # A run whose end the store refused stays ``ending``, a working state (its mark was written before the end).
        if child.status in WORKING_STATUSES:
            raise StoreError(
                "the delegated run ended, but the store could not record its end",
                {"run_id": child.id, "stored_status": child.status},
            )
        needs: str = await needs_of(self._runtime.store, child.id)
        return DelegateOutcome(run=child, tainted=handle.gate.tainted, needs=needs)

    async def _after_cut(
        self, helper: RunHandle, parent: RunRecord, agent: AgentRecord | None, plan_step: int | None
    ) -> None:
        """The detachable call that waited for ``helper`` was cut. When the run that made it goes on (the call met its
        time limit, or the program that drives the run was cut and is started again), the helper works on and that run
        is told so in one note (item 4406): 4 helpers and 2.7 hours of their work were lost in 30 days. A run that was
        stopped or has ended, a daemon that stops and a command whose helpers end with it stop the helper, as does a
        chat with no room for one more. The page of the run that waits reads its events up to its own end: the end of a
        helper stopped here is stored first."""
        asking: RunHandle | None = self._handles.get(parent.id)
        if asking is None or asking.cancel.is_set() or self._stopping or self._leaves_queues:
            await self._stop_and_wait(helper)
            return
        try:
            await self._detach(helper, parent, plan_step, False)
        except (DotError, sqlite3.Error, OSError) as error:
            log.error("cut_helper_not_left_at_work", run_id=helper.run_id, parent_run_id=parent.id, error=str(error))
            # No room in the chat, or the store cannot keep it: the helper was stopped. One kept before what failed
            # (its page's event) works on, and the run is told as of any.
            if helper.run_id not in self._detached:
                return
        # One that ended meanwhile reports by itself.
        if handle_ended(helper):
            return
        try:
            asking.inbox.put_nowait(works_on_note(helper.run_id, agent, plan_step))
        except asyncio.QueueShutDown:
            await self._stop_detached(
                parent.id, [one for one in self._detached.values() if one.helper_run_id == helper.run_id]
            )

    async def _stop_and_wait(self, helper: RunHandle) -> None:
        """Stop ``helper`` unless it has ended, and wait until its end is stored."""
        if helper.run_id in self._handles:
            self.cancel(helper.run_id)
        await helper.finished.wait()

    async def _stop_untold(self, parent_run_id: str, unread: Sequence[UserInput]) -> None:
        """Stop the helpers of cut calls that the run ``parent_run_id``, which ends, never read to be at work (its
        ``unread`` notes): it ended while the call was still open, with an answer that does not wait for them, and
        nobody would want their reports (item 4406)."""
        untold: set[str | None] = {sent.works_on for sent in unread}
        await self._stop_detached(
            parent_run_id, [one for one in self._detached.values() if one.helper_run_id in untold]
        )

    async def _released_before_end(self, helper: RunHandle, parent_run_id: str, wait: bool) -> bool:
        """Whether the wait for ``helper`` is given up before it ends (item 1351): it was asked not to wait, or a
        message of the owner's own reached the inbox of the run that waits (:meth:`RunInbox.owner_arrival`, as
        ``wait_until`` ends on it): a note of Dot's from another run (a helper's report, a work order, a chat's note)
        is no one asking the run to give way, and tells it nothing false of the owner (item 2717). A message that is
        there already releases it as soon as the helper has started; the helper's own end wins when both come
        together. The message stays in the inbox for the run's loop to read."""
        parent: RunHandle | None = self._handles.get(parent_run_id)
        if not wait:
            return not handle_ended(helper)
        if parent is None:
            return False
        ended: asyncio.Future[bool] = asyncio.ensure_future(helper.finished.wait())
        heard: asyncio.Future[None] = asyncio.ensure_future(parent.inbox.owner_arrival())
        racing: set[asyncio.Future[bool] | asyncio.Future[None]] = {ended, heard}
        try:
            await asyncio.wait(racing, return_when=asyncio.FIRST_COMPLETED)
        finally:
            ended.cancel()
            heard.cancel()
            await asyncio.wait(racing)
        return not handle_ended(helper)

    def _refuse_unroomed_launch(self, parent: RunRecord, detachable: bool, wait: bool) -> None:
        """Before :meth:`delegate` launches a run it would let go on at once (item 2893), refuse it when its parent's
        chat has no room: a lead that tried again at every step started a run and a chat for each, and stopped each."""
        if not wait and detachable and not self._leaves_queues:
            self._refuse_without_room(parent)

    def _refuse_without_room(self, parent: RunRecord) -> None:
        """Refuse, with a ``RunConflict``, another helper going on in the background of ``parent``'s chat when it
        already has :data:`MOST_DETACHED_PER_CHAT`."""
        if sum(1 for one in self._detached.values() if one.thread_id == parent.thread_id) >= MOST_DETACHED_PER_CHAT:
            raise RunConflict(
                f"this chat already has {MOST_DETACHED_PER_CHAT} helpers working in the background: wait for one of "
                "them to report before starting another",
                {"run_id": parent.id, "thread_id": parent.thread_id},
            )

    async def _detach(
        self, helper: RunHandle, parent: RunRecord, plan_step: int | None, asked: bool
    ) -> DelegateOutcome:
        """Let ``helper`` go on without the run that delegated it: it is kept (in memory and in the store, so that a
        restart tells its report too), its parent's page hears that it works in the background, and
        :meth:`_follow_helper` waits for its end. Refused, with the helper stopped, when the chat already lets
        :data:`MOST_DETACHED_PER_CHAT` helpers go on: the helper is cancelled and the end stored before the refusal, as
        a stop of its parent would."""
        try:
            self._refuse_without_room(parent)
        except RunConflict:
            await uncancelled(self._stop_and_wait(helper))
            raise
        entry: DetachedHelper = DetachedHelper(
            helper_run_id=helper.run_id,
            parent_run_id=parent.id,
            thread_id=parent.thread_id,
            step=plan_step,
            since=time.time(),
        )
        # Before anything awaits, so that calls let go together each find the room the others took.
        self._detached[helper.run_id] = entry
        await uncancelled(self._keep_followed(helper, entry))
        await self._runtime.bus.emit(
            parent.id,
            HELPER_RELEASED_EVENT,
            {"run_id": helper.run_id, "step": plan_step, "asked": asked},
            True,
        )
        log.info("helper_detached", run_id=helper.run_id, parent_run_id=parent.id, thread_id=parent.thread_id)
        return DelegateOutcome(
            run=await self._runtime.store.get_run(helper.run_id),
            tainted=helper.gate.tainted,
            detached=True,
            asked_no_wait=asked,
        )

    async def _keep_followed(self, helper: RunHandle, entry: DetachedHelper) -> None:
        """Keep ``entry``, which its caller put among :attr:`_detached`, in the store too, and follow its helper to its
        end (:meth:`_follow_helper`). Run to its end whatever becomes of the caller (:func:`uncancelled`), so no kept
        helper is left unfollowed. When the store refuses it, it is forgotten again, the helper is stopped and the
        store's error is raised."""
        try:
            await keep_detached(self._runtime.store, entry)
        except Exception:
            self._detached.pop(helper.run_id, None)
            await self._stop_and_wait(helper)
            raise
        follower: asyncio.Task[None] = asyncio.create_task(
            self._follow_helper(helper, entry), name=f"follow-{helper.run_id}"
        )
        self._followers.add(follower)
        follower.add_done_callback(self._followers.discard)

    async def _follow_helper(self, helper: RunHandle, entry: DetachedHelper) -> None:
        """Wait for a helper that works on without its parent, and tell its chat when it ends (item 1351). A helper that
        its parent's end stopped (:meth:`_stop_detached_of`) is no longer in :attr:`_detached` and tells nothing; so
        does one the daemon's stop ended, whose report the next start tells (:meth:`tell_helper_reports`). What goes
        wrong in the telling is logged: nothing awaits this task, and the report stays kept."""
        await helper.finished.wait()
        if self._stopping or self._detached.pop(entry.helper_run_id, None) is None:
            return
        try:
            self._untold.setdefault(entry.thread_id, []).append(entry)
            await self._group_report_grace(entry)
            await self._tell_helper_reports(entry.thread_id)
        except Exception:
            log.exception("helper_report_not_told", run_id=entry.helper_run_id, thread_id=entry.thread_id)

    async def _group_report_grace(self, entry: DetachedHelper) -> None:
        """Wait :data:`GROUP_REPORT_GRACE_S` before an agent's report is told (item 2893), the report kept meanwhile:
        agents of a group chat that end within moments of each other are told to the lead in one run, not one run
        each, for the first to be told takes every report that waits and the others find none."""
        run: RunRecord = await self._runtime.store.get_run(entry.helper_run_id)
        if reports_as_agent(run):
            await asyncio.sleep(GROUP_REPORT_GRACE_S)

    async def _stop_detached_of(self, parent_run_id: str) -> None:
        """Stop the helpers a run that does not end done let go on, and wait until their ends are stored: the end of a
        run is stored after the ends of the helpers it started (item 197), the ones it still waited for and the ones it
        stopped waiting for. Their reports are not told: the run that started them was stopped or failed, and what it
        had asked is over. A run that ends done leaves its helpers at work: its chat is told when they end."""
        await self._stop_detached(
            parent_run_id, [one for one in self._detached.values() if one.parent_run_id == parent_run_id]
        )

    async def _stop_detached_in(self, thread_ids: Collection[str]) -> list[str]:
        """Stop the helpers that work on in the chats ``thread_ids`` whatever run let them go, the owner's Stop of a
        chat whose run ended done and left its agents at work (item 2893), and return their run ids."""
        stopped: list[DetachedHelper] = [one for one in self._detached.values() if one.thread_id in thread_ids]
        await self._stop_detached("", stopped)
        return [one.helper_run_id for one in stopped]

    async def _stop_detached(self, parent_run_id: str, stopped: list[DetachedHelper]) -> None:
        """Stop the helpers ``stopped``, kept as those of ``parent_run_id`` (what the log names), and wait until their
        ends are stored."""
        if not stopped:
            return
        for entry in stopped:
            del self._detached[entry.helper_run_id]
        try:
            await forget_detached(self._runtime.store, [one.helper_run_id for one in stopped])
        except DotError as exc:
            log.error("detached_helpers_not_forgotten", run_id=parent_run_id, error=exc.message, context=exc.context)
        for entry in stopped:
            if entry.helper_run_id in self._handles:
                self.cancel(entry.helper_run_id)
        await asyncio.gather(
            *(handle.finished.wait() for one in stopped if (handle := self._handles.get(one.helper_run_id)) is not None)
        )

    async def _wait_detached_of(self, parent_run_id: str) -> None:
        """Wait until the helpers that ``parent_run_id`` let go on have ended, as the daemon's stop ends them
        (:meth:`shutdown`), so that the end of the run is stored after theirs (item 197). They stay kept, in memory
        and in the store: the daemon's next start resumes them, or tells why it did not (item 1668)."""
        await asyncio.gather(
            *(
                handle.finished.wait()
                for one in self._detached.values()
                if one.parent_run_id == parent_run_id and (handle := self._handles.get(one.helper_run_id)) is not None
            )
        )

    def _top_run_on(self, thread_id: str) -> RunHandle | None:
        """The run at work in this process in the chat ``thread_id`` that the owner's chat is, not a helper's: the run
        a note for the chat goes to."""
        return next(
            (
                handle
                for handle in self._handles.values()
                if handle.thread_id == thread_id and handle.parent_run_id is None
            ),
            None,
        )

    async def _helper_note(self, entry: DetachedHelper) -> _HelperNote | Literal["gone", "working"]:
        """The note that tells a run a helper ended, with whether the helper read content third parties can author
        (:meth:`_ended_tainted`); ``"gone"`` when the helper's record is gone (the chat it was in was deleted): nothing
        to tell; ``"working"`` when the store still has the helper at work, its end refused and kept to be stored
        later (:meth:`store_left_ends`): the report is kept, not dropped, and told by the next run of the chat."""
        try:
            run: RunRecord = await self._runtime.store.get_run(entry.helper_run_id)
        except NotFoundError:
            log.warning("detached_helper_gone", run_id=entry.helper_run_id)
            return "gone"
        if run.status in WORKING_STATUSES:
            log.warning("detached_helper_end_not_stored", run_id=entry.helper_run_id, thread_id=entry.thread_id)
            return "working"
        tainted: bool = await self._ended_tainted(run.id)
        needs: str = await needs_of(self._runtime.store, run.id)
        outcome: DelegateOutcome = DelegateOutcome(run=run, tainted=tainted, needs=needs)
        if cut_by_restart(run):
            # Cut by the daemon's own end and not resumed (item 1668): no failure of the helper's, and said so.
            why_not: str = self._not_resumed.get(run.id, "the daemon stopped before it could be")
            return _HelperNote(
                cut_report_note(outcome, entry, why_not),
                tainted,
                ReportedBack(report=report_words(run.result), agent_id=None, agent_name=None),
            )
        bot: AgentRecord | None = None
        if run.agent_id is not None and reports_as_agent(run):
            with contextlib.suppress(NotFoundError):
                bot = await self._runtime.store.get_agent(run.agent_id)
        others: list[str] | None = None if bot is None else await self._others_working(entry)
        reported: ReportedBack = ReportedBack(
            report=report_words(run.result),
            agent_id=None if bot is None else bot.id,
            agent_name=None if bot is None else bot.name,
            group=bot is not None and await in_group_chat(self._runtime.store, entry.thread_id, bot.id),
        )
        return _HelperNote(late_report_note(outcome, entry, bot, others), tainted, reported)

    async def _others_working(self, entry: DetachedHelper) -> list[str]:
        """The names of the agents of ``entry``'s chat, other than the one that reported, whose run still works there
        (item 2893): what the lead is told so that it does not summarise while they do."""
        names: list[str] = []
        for run in await self._at_work_for(entry.thread_id):
            if run.id == entry.helper_run_id or run.agent_id is None or not reports_as_agent(run):
                continue
            with contextlib.suppress(NotFoundError):
                names.append((await self._runtime.store.get_agent(run.agent_id)).name)
        return names

    async def _at_work_for(self, thread_id: str) -> list[RunRecord]:
        """The runs of the helpers that work in the background for the chat ``thread_id``."""
        kept: list[DetachedHelper] = [one for one in self._detached.values() if one.thread_id == thread_id]
        runs: list[RunRecord] = [await self._runtime.store.get_run(one.helper_run_id) for one in kept]
        return [run for run in runs if run.status in WORKING_STATUSES]

    async def helpers_at_work(self, thread_id: str) -> list[str]:
        """The helpers at work in the background for the chat ``thread_id``, as a run reads them (item 4406): an agent
        a message went to by its name, any other by the first line of its goal and its run's id."""
        names: list[str] = []
        for run in await self._at_work_for(thread_id):
            name: str = f"{thread_title(run.goal)} (run {run.id})"
            if run.agent_id is not None and reports_as_agent(run):
                with contextlib.suppress(NotFoundError):
                    name = (await self._runtime.store.get_agent(run.agent_id)).name
            names.append(name)
        return names

    async def _hand_reports_to_new_run(self, thread_id: str, run_id: str) -> None:
        """A run starts in a chat whose helpers' reports no run has read (the owner's message after a stop, a queued
        message, a resumed run): it reads them at its first step. What goes wrong is logged: the run is under way, and
        the reports stay for the next one."""
        try:
            await self._hand_helper_reports(thread_id, run_id)
        except Exception:
            log.exception("helper_reports_not_handed", thread_id=thread_id, run_id=run_id)

    def _put_back_untold(self, thread_id: str, entries: Sequence[DetachedHelper]) -> None:
        """Keep ``entries`` as the helpers of the chat whose report no run has read, before any that came
        meanwhile."""
        if entries:
            self._untold[thread_id] = [*entries, *self._untold.get(thread_id, [])]

    async def _hand_reports_to_run_at_work(self, thread_id: str) -> None:
        """Hand the chat's waiting reports to the run at work in it, when one is."""
        target: RunHandle | None = self._top_run_on(thread_id)
        if target is not None:
            await self._hand_reports_to_new_run(thread_id, target.run_id)

    async def _forget_told(self, helper_run_ids: Sequence[str]) -> None:
        """Keep nothing more of the helpers whose report a run read, or that left no record to tell of."""
        for helper_run_id in helper_run_ids:
            self._not_resumed.pop(helper_run_id, None)
        await uncancelled(forget_detached(self._runtime.store, helper_run_ids))

    async def _hand_helper_reports(self, thread_id: str, run_id: str) -> None:
        """Hand the reports of the helpers of the chat that ended to the run ``run_id`` at work in it, as notes of
        Dot's it reads at its next step, each marking it as the helper's content marks. Those the run does not take,
        because it ended meanwhile, stay for the chat's next run, as does a helper whose end the store has not taken
        yet. One it takes is kept until its end says whether it read it (:meth:`_settle_reports`). The notes are built
        first, from the store; a report another run was handed in that time is not handed again."""
        built: list[tuple[DetachedHelper, _HelperNote | Literal["gone", "working"]]] = [
            (entry, await self._helper_note(entry)) for entry in tuple(self._untold.get(thread_id, ()))
        ]
        gone: list[str] = []
        try:
            # No await in this loop: a report is with the run and out of the waiting list in one step.
            for entry, found in built:
                waiting: list[DetachedHelper] = self._untold.get(thread_id, [])
                if found == "working" or entry not in waiting:
                    continue
                if isinstance(found, _HelperNote):
                    self.note(run_id, found.text, found.tainted, entry.helper_run_id, None, found.reported)
                    self._handed.setdefault(run_id, []).append(entry)
                else:
                    gone.append(entry.helper_run_id)
                waiting.remove(entry)
                if not waiting:
                    del self._untold[thread_id]
        except RunConflict:
            log.info("helper_report_left_by_a_run_that_ended", thread_id=thread_id, run_id=run_id)
        finally:
            await self._forget_told(gone)

    async def _settle_reports(self, run: RunRecord, status: RunStatus, unread: Sequence[UserInput]) -> None:
        """``run``, which was handed helpers' reports, ends with ``status``: those it read are forgotten, and those it
        never read (:func:`unread_reports`) wait again for the chat's next run. A failure of the store is logged and
        raises nothing, so the run's end keeps its answers and messages all the same; the store still names the helpers,
        and the next start tells what was not read."""
        handed: list[DetachedHelper] = self._handed.pop(run.id, [])
        if not handed:
            return
        try:
            lost: list[DetachedHelper] = unread_reports(
                handed,
                {sent.helper_run_id for sent in unread},
                await self._runtime.store.load_messages(run.thread_id, 0),
                status == "done",
            )
            self._put_back_untold(run.thread_id, lost)
            await self._forget_told([one.helper_run_id for one in handed if one not in lost])
        except (DotError, sqlite3.Error, OSError):
            log.exception("helper_reports_not_settled", run_id=run.id, status=status)

    async def _tell_helper_reports(self, thread_id: str) -> None:
        """Tell a chat that helpers its run stopped waiting for ended (item 1351), as a command in the background that
        ended is told (:meth:`_tell_ended_commands`): the run at work in the chat reads each report at its next step,
        in a note of Dot's; a chat with no run at work gets a run started for it (:meth:`wake_for_helpers`); a chat
        whose run is ending is told when that run's end moves its queue (:meth:`_follow_queue`)."""
        if self._stopping or not self._untold.get(thread_id):
            return
        target: RunHandle | None = self._top_run_on(thread_id)
        if target is not None:
            await self._hand_helper_reports(thread_id, target.run_id)
            return
        await self.wake_for_helpers(thread_id)

    async def _wake_held(self, newest: RunRecord) -> bool:
        """Whether the chat's newest run holds the helpers' wake (items 1351, 1669, 4066)."""
        store: Store = self._runtime.store
        return (
            await held_by_owner(store, newest.id)
            or newest.parent_run_id is not None
            or await plan_limit_resumes.entry_of(store, newest.id) is not None
            or (newest.status != "done" and not await self._wakes_after(newest))
        )

    def _said_in_a_call(self, told: Sequence[DetachedHelper]) -> tuple[str, ...]:
        """How the reports ``told`` are answered when a call asked for one of them (item 4359); else nothing."""
        return (READ_IN_A_CALL,) if any(entry.parent_run_id in self._said_on_calls for entry in told) else ()

    @_enters
    async def wake_for_helpers(self, thread_id: str) -> RunRecord | None:
        """Start the run that tells the chat ``thread_id`` what the helpers it let go on reported, when no run works
        there (item 1351). It starts as the chat's next message would, with its choices and agent, under the guards
        of a command that ended in the background (:meth:`_tell_ended_commands`): not while a run works on the chat or
        ends there, or its queue holds or waits, or after the chat's newest run did not end done (the owner's next
        run reads the reports instead, at its first step), or under the emergency stop; ``None`` then. A newest run
        that nothing of the owner's ended is no reason to wait for them (item 1669): one the daemon's end cut off, and
        one the Claude plan's usage limit ended, once the plan's window has reset (:meth:`_wake_at` wakes the chat
        then), unless it was held for the owner. The owner's Stop and every other end still leave the reports to the
        owner's next run. The reports
        are Dot's note (:data:`HELPER_SOURCE`, none of the owner's words), which the run reads first; it starts
        untrusted when a helper read content third parties can author, or the chat's newest run ended so."""
        if self._stopping or self._leaves_queues or not self._untold.get(thread_id):
            return None
        if await asyncio.to_thread(failsafe_path().exists):
            return None
        store: Store = self._runtime.store
        async with self._draining:
            if thread_id in self._claimed or self._active_on(thread_id) is not None or self._ending_on(thread_id):
                return None
            runs: list[RunRecord] = await store.list_runs(1, thread_id)
            if not runs:
                return None
            newest: RunRecord = runs[0]
            if await self._wake_held(newest):
                return None
            if await store.queue_held(thread_id) or await store.list_queued(thread_id):
                return None
            entries: list[DetachedHelper] = self._untold.pop(thread_id, [])
            try:
                notes: list[str] = []
                tainted: bool = False
                told: list[DetachedHelper] = []
                gone: list[str] = []
                waiting: list[DetachedHelper] = []
                for entry in entries:
                    found: _HelperNote | Literal["gone", "working"] = await self._helper_note(entry)
                    if found == "working":
                        waiting.append(entry)
                    elif isinstance(found, _HelperNote):
                        told.append(entry)
                        notes.append(found.text)
                        tainted = tainted or found.tainted
                    else:
                        gone.append(entry.helper_run_id)
                if not notes:
                    await self._forget_told(gone)
                    self._put_back_untold(thread_id, waiting)
                    return None
                choices: ChatChoices = await self._choices_of(thread_id, newest)
                info: ModelInfo = await self._runtime.router.model_info(
                    parse_model_ref(choices.model if choices.model is not None else self.main_model())
                )
                effort: Effort | None = (
                    choices.effort if choices.effort is not None and _offers(info, choices.effort) else None
                )
                notes.extend(self._said_in_a_call(told))
                text: str = "\n\n".join(notes)
                goal: str = (
                    "A helper that worked in the background ended: its report is in this message."
                    if len(told) == 1
                    else f"{len(told)} helpers that worked in the background ended: their reports are in this message."
                )
                opening: RunOpening = RunOpening(
                    text=text,
                    files=(),
                    resumed=None,
                    once=None,
                    carried=(newest.id,),
                    picks=NO_PICKS,
                    owner_words=(),
                    tainted=tainted,
                    # The helpers' reports are hand-backs: the run they wake is as far from the start of its chain as
                    # the furthest of them (item 1741).
                    hops=await self._hops_among((newest.id, *(one.helper_run_id for one in told))),
                    from_run_id=newest.id,
                    helper_reports=tuple(told),
                )
                # The mode is read from Dot's own words, not from the reports, which a third party may have written.
                mode: RunMode = resolved_mode(choices.mode, goal)
                run, _ = await self._launch(
                    goal,
                    "task" if mode == "chat" else mode,
                    choices.model,
                    thread_id,
                    HELPER_SOURCE,
                    None,
                    effort,
                    choices.speed,
                    choices.approvals,
                    choices.goal_mode,
                    opening,
                    newest.agent_id,
                )
            except HopLimitReached as exc:
                # Stopped by the hop limit, the owner has a card: the reports wait for the run that goes on (item 1741).
                self._put_back_untold(thread_id, entries)
                log.warning("helper_report_left_by_the_hop_limit", thread_id=thread_id, error=exc.message)
                return None
            except RunConflict as exc:
                # A message of the owner's started the chat meanwhile. That run may have looked for reports while they
                # were out of the waiting list here, so they are handed to it now (item 3796); one that has not
                # started its first step yet looks itself.
                self._put_back_untold(thread_id, entries)
                log.info("helper_report_left_to_the_run_that_started", thread_id=thread_id, error=exc.message)
                await self._hand_reports_to_run_at_work(thread_id)
                return None
            except BaseException:
                self._put_back_untold(thread_id, entries)
                raise
            await self._forget_told(gone)
            self._put_back_untold(thread_id, waiting)
        await self._queue_changed(thread_id, run.id, newest.id, None)
        log.info("helper_report_run_started", thread_id=thread_id, run_id=run.id)
        return run

    async def _wakes_after(self, newest: RunRecord) -> bool:
        """Whether helpers' reports wake a chat whose newest run ``newest`` did not end done (item 1669): the daemon's
        own end cut it off (:func:`~dotagent.agent.resume.cut_by_restart`), or the Claude plan's usage limit ended it
        (its ``run_finished`` error is of the kind ``plan_limit``) and the plan's window has reset. A window that resets
        later wakes the chat at that time (:meth:`_wake_at`); a reset the plan did not name is taken as passed. A run
        that was left to the owner after the reset (:meth:`_hold_plan_resume`, item 4209) or after the restart
        (:meth:`_resume_on_start`, item 4233) is theirs to go on with. With no hold written (the start found
        nothing sent, or never looked: Dot was down past the resume window, or resuming is off), a report judges the
        cut calls here and writes the hold (item 4247), so that later reports read that one event."""
        if cut_by_restart(newest):
            if await self._runtime.store.last_event(newest.id, RESTART_RESUME_HELD_EVENT) is not None:
                return False
            with _decoding(newest.id):
                calls, held = await read_interrupted_calls(self._runtime, newest)
            if held:
                return False
            if not any(held_back(call) for call in calls):
                return True
            if newest.parent_run_id is None:
                await self._runtime.store.keep_restart_resume_held(newest.id)
            return False
        resets_at: float | None
        limited, resets_at = plan_limit_of(await self._runtime.store.last_event(newest.id, "run_finished"))
        if not limited:
            return False
        if resets_at is not None and resets_at > time.time():
            self._wake_at(newest.thread_id, resets_at)
            return False
        return await self._runtime.store.last_event(newest.id, plan_limit_resumes.HELD_EVENT) is None

    def _wake_at(self, thread_id: str, when: float) -> None:
        """Tell the chat ``thread_id`` its helpers' reports at ``when`` (epoch seconds), once, unless the daemon ends
        first (its end cancels the wait): a chat whose run the plan's usage limit ended is woken when the plan's window
        resets (item 1669). A wake already set for the chat stands."""
        if thread_id in self._timed_wakes:
            return

        async def wake() -> None:
            try:
                await asyncio.sleep(max(0.0, when - time.time()) + _AFTER_RESET_S)
                del self._timed_wakes[thread_id]
                await self._tell_helper_reports(thread_id)
            except DotError as exc:
                log.warning("helper_reports_not_told_after_reset", thread_id=thread_id, error=exc.message)

        self._timed_wakes[thread_id] = asyncio.create_task(wake(), name=f"wake-{thread_id}")
        log.info("helper_reports_wait_for_reset", thread_id=thread_id, resets_at=when)

    async def tell_helper_reports(self) -> int:
        """For the daemon, when it starts (item 1351): tell the chats the reports of the helpers that worked on without
        their run when the daemon last stopped, each as :meth:`_take_up_kept` finds it. Returns how many reports were
        left to tell."""
        store: Store = self._runtime.store
        kept: list[DetachedHelper] = await kept_detached(store)
        gone: list[str] = []
        threads: set[str] = set()
        chats: dict[str, list[DetachedHelper]] = {}
        for entry in kept:
            if entry.helper_run_id not in self._detached:
                chats.setdefault(entry.thread_id, []).append(entry)
        for thread_id, entries in chats.items():
            history: list[Message] = await store.load_messages(thread_id, 0)
            for entry in entries:
                found: Literal["report", "later", "over"] = await self._take_up_kept(entry, history)
                if found == "over":
                    gone.append(entry.helper_run_id)
                elif found == "report":
                    self._add_untold(entry)
                    threads.add(thread_id)
        if gone:
            await forget_detached(store, gone)
        for thread_id in threads:
            # A chat that cannot be told now (its model has no key, say) keeps its reports for the chat's next run: it
            # never keeps the daemon from starting, which the owner needs to fix the key.
            try:
                await self._tell_helper_reports(thread_id)
            except DotError as exc:
                log.warning("helper_reports_not_told_at_start", thread_id=thread_id, error=exc.message)
        return sum(len(entries) for entries in self._untold.values())

    async def _take_up_kept(
        self, entry: DetachedHelper, history: Sequence[Message]
    ) -> Literal["report", "later", "over"]:
        """What the daemon's start does with a kept helper. ``"over"``: its record is gone, or its report stands in its
        chat already (``history``, the chat's messages), read by a run whose end was not recorded. ``"later"``: another
        process drives it still, and its end is heard there (:meth:`_follow_other_end`); or the daemon's own end cut it
        off (a crash, a stop or a restart) and it is resumed (item 1668, :meth:`_resume_helper`), its chat told when the
        resumed helper ends. ``"report"``: its chat is to be told from its record, one that could not be resumed as cut
        off by the restart, with why, not as a failure."""
        store: Store = self._runtime.store
        try:
            run: RunRecord = await store.get_run(entry.helper_run_id)
        except NotFoundError:
            return "over"
        if run.status in WORKING_STATUSES:
            self._awaited[run.id] = entry
            return "later"
        if report_in(history, run.id):
            return "over"
        if cut_by_restart(run):
            why_not: str | None = await self._resume_helper(entry, run)
            if why_not is None:
                return "later"
            self._not_resumed[run.id] = why_not
        return "report"

    def _add_untold(self, entry: DetachedHelper) -> None:
        """Have the report of ``entry`` wait for a run of its chat, once."""
        if all(one.helper_run_id != entry.helper_run_id for one in self._untold.get(entry.thread_id, [])):
            self._untold.setdefault(entry.thread_id, []).append(entry)

    async def _tell_awaited(self, run_id: str) -> None:
        """Tell the chat of a kept helper that another process drove that it ended."""
        entry: DetachedHelper | None = self._awaited.pop(run_id, None)
        if entry is not None:
            self._add_untold(entry)
            await self._tell_helper_reports(entry.thread_id)

    async def _resume_helper(self, entry: DetachedHelper, old: RunRecord) -> str | None:
        """Resume the helper ``old``, which the daemon's own end cut off while it worked in the background for its chat
        (item 1668), as a root run the end cut off is resumed (:meth:`_resume`): a new helper run in its chat, with its
        goal, mode, model and choices, under the same parent, whose first message is the note that says how it was cut
        and what its step's calls did. It is kept and followed in ``entry``'s place, so that its chat is told its
        report when it ends, and the parent's page hears that it goes on (:data:`HELPER_RESUMED_EVENT`). Returns why it
        was not resumed (:func:`~dotagent.agent.resume.helper_not_resumed`, or the error that refused it), ``None``
        when it was."""
        store: Store = self._runtime.store
        cut: HandOff | None = cut_off_by(old)
        if cut is None:
            raise RunConflict("only a helper the daemon's end cut off is resumed", {"run_id": old.id})
        try:
            calls: tuple[InterruptedCall, ...] = await interrupted_calls(self._runtime, old)
            why_not: str | None = helper_not_resumed(
                old,
                await self._newest_run_id(old.thread_id),
                calls,
                await store.last_event(old.id, RESUMED_EVENT) is not None,
                self._resume_mode,
                time.time(),
                self._runtime.config.agent.resume_within_s,
            )
            if why_not is None and (
                await held_by_owner(store, old.id) or await held_by_owner(store, entry.parent_run_id)
            ):
                why_not = "the owner held it with a ✋, so it waits for them alone (item 4288)"
            if why_not is not None:
                log.info("helper_not_resumed", run_id=old.id, thread_id=entry.thread_id, why=why_not)
                return why_not
            resumption: Resumption = await self._resumption(old, cut, calls, True)
            run, handle = await self._launch(
                old.goal,
                old.mode,
                old.model,
                old.thread_id,
                old.source,
                entry.parent_run_id,
                old.effort,
                old.speed,
                old.approvals,
                old.goal_mode,
                RunOpening(
                    text=resume_note(old.goal, resumption),
                    files=(),
                    resumed=resumption,
                    once=old.once,
                    carried=(),
                    picks=NO_PICKS,
                    owner_words=(),
                    hops=old.hops,
                    from_run_id=old.id,
                    handed_from=old.id,
                ),
                old.agent_id,
            )
        except DotError as exc:
            log.warning("helper_resume_failed", run_id=old.id, error=exc.message, context=exc.context)
            return f"resuming it failed: {exc.message}"
        resumed: DetachedHelper = entry.model_copy(update={"helper_run_id": run.id, "resumed_from": old.id})
        self._detached[run.id] = resumed
        await uncancelled(self._keep_followed(handle, resumed))
        await forget_detached(store, [old.id])
        await self._runtime.bus.emit(
            entry.parent_run_id,
            HELPER_RESUMED_EVENT,
            {"run_id": run.id, "from_run_id": old.id, "step": entry.step},
            True,
        )
        log.info("helper_resumed", run_id=run.id, from_run_id=old.id, parent_run_id=entry.parent_run_id, cut_off=cut)
        return None

    def at_work_in(self, thread_id: str) -> bool:
        """Whether a run of this process is claimed for, or works in, the chat ``thread_id`` now, before its record
        says so."""
        return thread_id in self._claimed or any(handle.thread_id == thread_id for handle in self._handles.values())

    async def _call_effort(self, model: str | None, effort: Effort | None) -> Effort | None:
        """The level a message said in a call is answered at (item 4359): the lowest, where the model offers it, as the
        owner waits on the line and longer work goes to a helper; else ``effort``, the chat's."""
        info: ModelInfo = await self._runtime.router.model_info(
            parse_model_ref(model if model is not None else self.main_model())
        )
        return "low" if _offers(info, "low") else effort

    async def _helper_effort(self, parent: RunRecord) -> Effort | None:
        """The level of a helper of ``parent``: the parent's, but for a message said in a call, which is answered at a
        lower one (:meth:`_call_effort`): there the chat's own."""
        if parent.id not in self._said_on_calls:
            return parent.effort
        choices: ChatChoices | None = await self._runtime.store.chat_choices(parent.thread_id)
        kept: Effort | None = None if choices is None else choices.effort
        return self._runtime.config.models.effort if kept is None else kept

    async def _launch_helper(
        self,
        goal: str,
        mode: RunMode,
        model: str | None,
        parent: RunRecord,
        agent: AgentRecord | None,
        helper_of: str | None,
        thread_id: str | None,
        opening: str | None,
        tainted: bool,
        carried: tuple[str, ...],
    ) -> tuple[RunRecord, RunHandle]:
        """Launch the delegated run of :meth:`delegate`: a helper in a chat of its own (``thread_id`` ``None``), or
        the agent's run in its chat, going on from that chat's last run (``carried``: it reads its words, so it
        starts as tainted as that run ended, item 952)."""
        source: str = DELEGATE_SOURCE if agent is None else TEAM_SOURCE
        return await self._launch(
            goal,
            mode,
            parent.model if model is None else model,
            thread_id,
            source,
            parent.id,
            await self._helper_effort(parent) if agent is None or agent.effort is None else agent.effort,
            parent.speed,
            parent.approvals
            if agent is None or agent.approvals is None
            else stricter_approvals(parent.approvals, agent.approvals),
            False,
            RunOpening(
                text=goal if opening is None else opening,
                files=(),
                resumed=None,
                once=None,
                carried=carried,
                picks=NO_PICKS,
                owner_words=(),
                tainted=tainted,
                # One hand-off further than the run that hands the work on (item 1741).
                hops=parent.hops + 1,
                from_run_id=parent.id,
            ),
            helper_of,
        )

    def steer(
        self,
        run_id: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        *,
        source: str = UI_SOURCE,
        sent_as: str = "",
        pending_steer: str | None = None,
    ) -> None:
        """Hand the running agent an extra instruction and its attachments; it reads them before its next step, and a
        run about to end with its answer reads them first, unless it is past its limit and ends with that reply. A run
        whose end is being recorded reads nothing more, so a message to it is refused like one to a run that has
        ended. ``source`` is where the owner sent it from: a message that reached the run too late for it to read
        waits in its chat's queue with it, so that a spoken one still asks for the owner's tap (items 2652 and
        2737). ``sent_as`` names the message for the page that sent it (:attr:`UserInput.sent_as`)."""
        handle: RunHandle = self._handle(run_id)
        try:
            handle.inbox.put_nowait(
                UserInput(
                    text=text,
                    files=files,
                    question_id=None,
                    vouches=True,
                    said=text,
                    source=source,
                    sent_as=sent_as,
                    pending_steer=pending_steer,
                )
            )
        except asyncio.QueueShutDown as exc:
            raise RunConflict("the run is not active", {"run_id": run_id}) from exc
        mark_steered(run_id, handle.thread_id)
        self._listen(run_id, source, (text,))

    def _listen(self, run_id: str, source: str, texts: tuple[str, ...]) -> None:
        """Listen beside the run ``run_id`` to what the owner's messages ``texts`` tell of them (item 4367)."""
        if self._stopping or not notices(self._runtime, source):
            return
        task: asyncio.Task[None] = asyncio.create_task(
            notice(self._runtime, run_id, source, texts, self._heard), name=f"notice-{run_id}"
        )
        self._listening.add(task)
        task.add_done_callback(self._listening.discard)

    async def steer_claimed(
        self,
        run_id: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        sent_claim: SentClaim | None,
        *,
        source: str = UI_SOURCE,
    ) -> None:
        """Acknowledge ordinary chat input only after its words and its receipt share a durable owner."""
        handle = self._handle(run_id)
        store: Store = self._runtime.store
        if handle.parent_run_id is not None:
            # Helpers are not chats and cannot be placed in a chat queue.
            if sent_claim is None:
                self.steer(run_id, text, files, source=source)
                return
            try:
                await store.settle_sent(sent_claim, run_id)
                self.steer(run_id, text, files, source=source, sent_as=sent_claim.page_key)
            except BaseException:
                await uncancelled(store.retract_sent(sent_claim))
                raise
            return

        async def admit() -> None:
            key = await store.admit_steer(run_id, text, tuple(file.id for file in files), source, sent_claim)
            try:
                self.steer(
                    run_id,
                    text,
                    files,
                    source=source,
                    sent_as="" if sent_claim is None else sent_claim.page_key,
                    pending_steer=key,
                )
            except RunConflict:
                # The run is ending: its end starts the words as the chat's next run, or holds the queue (a Stop).
                log.info("steer_found_run_ended", thread_id=handle.thread_id, run_id=run_id)
                await store.queue_refused_steer(key)
                await self._queue_changed(handle.thread_id, None, None, None)
                await self._follow_ended(handle.thread_id)

        await uncancelled(admit())

    async def steer_at_work(
        self,
        thread_id: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        *,
        source: str = UI_SOURCE,
        sent_claim: SentClaim | None = None,
    ) -> str | None:
        """Steer the run of this process at work on ``thread_id`` with ``text`` and return its id (item 2441: a
        follow-up sent while the run works that the router left where it was sent);
        ``None`` when no run works there now, or its run ended while the message was routed, so that the caller queues
        the message, which then starts as the chat's next run. ``source`` goes with the message, for a run that reads
        it too late (item 2737); ``sent_claim`` is settled with it (:meth:`steer_claimed`)."""
        holder: RunHandle | None = self._active_on(thread_id)
        if holder is None:
            return None
        # A spoken request asks as one wherever it goes (item 2652), marked before the run can read the words.
        if source == VOICE_SOURCE:
            await self._steered_by_voice(holder)
        try:
            await self.steer_claimed(holder.run_id, text, files, sent_claim, source=source)
        except RunConflict:
            log.info("steer_found_run_ended", thread_id=thread_id, run_id=holder.run_id)
            return None
        return holder.run_id

    def tell(
        self,
        run_id: str,
        text: str,
        reaction: ReactionAct | None,
        owner_text: str = "",
        files: tuple[StoredAttachment, ...] = (),
        *,
        source: str = UI_SOURCE,
        follow_up: FollowUpOf | None = None,
        pending_steer: str | None = None,
    ) -> None:
        """Hand the running agent a note about a reaction of the owner (item 586), which it reads before its next
        step as it reads a steer; the note says what the owner did and what that asks. It is Dot's words, not the
        owner's: it clears no mark of untrusted content (``vouches`` is false) and the reviewer is given no
        instruction (``said`` is empty). ``reaction`` says what it does to the run (:data:`ReactionAct`): a ✋ holds
        it. ``None`` is the owner's own press that sends a queued follow-up on to the run (:meth:`steer_queued`), with
        its ``files``: the run is asked to change what it does and a held run goes on, as for a message, and
        ``owner_text``, the words they sent, is what the page draws as their message. ``source`` and ``follow_up`` go
        with those words when the run reads them too late (item 2737): the message waits in its chat's queue as the
        one it was, of that source and still following up what it did. A run whose end is being recorded reads nothing
        more, so a note to it is refused like a steer to a run that has ended."""
        handle: RunHandle = self._handle(run_id)
        try:
            handle.inbox.put_nowait(
                UserInput(
                    text=text,
                    files=files,
                    question_id=None,
                    vouches=False,
                    said="",
                    reaction=reaction,
                    owner_text=owner_text,
                    source=source,
                    follow_up=follow_up,
                    pending_steer=pending_steer,
                )
            )
        except asyncio.QueueShutDown as exc:
            raise RunConflict("the run is not active", {"run_id": run_id}) from exc

    def note(
        self,
        run_id: str,
        text: str,
        taints: bool,
        helper_run_id: str | None,
        work_report: WorkReport | None,
        reported: ReportedBack | None = None,
    ) -> None:
        """Hand the running agent a note of Dot's from another run (a chat's note, a work order, a helper's answer),
        which it reads before its next step as it reads a steer: Dot's words, which clear no mark and say nothing to
        the reviewer, as :meth:`tell`'s do, and which are no sign that the owner is there (item 974). ``taints`` marks
        the reading run when the note carries words of content third parties can author. ``helper_run_id`` names the
        helper whose report the note is (item 1686: its ``steer`` event says so), and ``work_report`` the work order
        whose end it tells (item 2451: its event carries the order's fields for the pages), ``None`` for any other note;
        ``reported`` is a helper's report's own words and author (item 2899), carried by the same event for the pages.
        Refused like a steer to a run that has ended."""
        handle: RunHandle = self._handle(run_id)
        try:
            handle.inbox.put_nowait(
                UserInput(
                    text=text,
                    files=(),
                    question_id=None,
                    vouches=False,
                    said="",
                    reaction="note",
                    taints=taints,
                    of_dot=True,
                    helper_run_id=helper_run_id,
                    reported=reported,
                    work_report=work_report,
                )
            )
        except asyncio.QueueShutDown as exc:
            raise RunConflict("the run is not active", {"run_id": run_id}) from exc

    async def peer_note(self, writer_run_id: str, run_id: str, text: str, taints: bool) -> None:
        """Hand the running agent ``run_id`` a note of the run ``writer_run_id`` of its group chat (item 2895), which it
        reads before its next step as it reads a steer, and a run about to end reads first (:meth:`RunInbox.asks`). It
        is Dot's words around an agent's, which no one's instruction: it clears no mark and says nothing to the
        reviewer, and it never cuts a model call short, so that two agents writing to each other do not abort each
        other's calls. ``taints`` marks the reading run when the writer read content third parties can author. A writer
        that asks as a run started by voice carries spoken words on, so its reader asks as one from then on, as the
        reader of :meth:`note_chat` does (issue #3932). Refused like a steer to a run that has ended."""
        handle: RunHandle = self._handle(run_id)
        if await self._marked_spoken(writer_run_id):
            await self._steered_by_voice(handle)
        try:
            handle.inbox.put_nowait(
                UserInput(
                    text=text,
                    files=(),
                    question_id=None,
                    vouches=False,
                    said="",
                    reaction="quiet",
                    taints=taints,
                    of_dot=True,
                    of_peer=True,
                )
            )
        except asyncio.QueueShutDown as exc:
            raise RunConflict("the run is not active", {"run_id": run_id}) from exc

    async def _live_members(self, chat_id: str, *, besides: str) -> list[RunRecord]:
        """The runs of agents working in the group chat ``chat_id`` in this process now, other than ``besides``."""
        store: Store = self._runtime.store
        found: list[RunRecord] = []
        for handle in list(self._handles.values()):
            if handle.parent_run_id is None or handle.run_id == besides:
                continue
            run: RunRecord = await store.get_run(handle.run_id)
            member: tuple[str, TeamRecord] | None = await member_chat(store, run)
            if member is not None and member[0] == chat_id and run.status in WORKING_STATUSES:
                found.append(run)
        return found

    async def tell_member(self, from_run_id: str, to_agent_id: str, text: str) -> None:
        """Write ``text`` from the run ``from_run_id`` to the agent ``to_agent_id`` of the same group chat (item 2895):
        the agent's run that works reads it before its next step. Starts nothing: an agent that does not work is told
        so, and the writer puts it in its answer, which the lead reads. Refused, with a ``RunConflict``, a message that
        says nothing (:func:`is_chatter`), what the limits of :class:`PeerLedger` keep (a run's messages, those to
        one agent, the notes a run takes in), and one to an agent that asks the owner less than the writer does now
        (:func:`_asks_less`), as :meth:`tell_part` refuses it."""
        store: Store = self._runtime.store
        sender: RunRecord = await store.get_run(from_run_id)
        member: tuple[str, TeamRecord] | None = await member_chat(store, sender)
        if member is None or sender.agent_id is None:
            raise RunConflict(
                "only an agent working in a group chat writes to another agent here", {"run_id": from_run_id}
            )
        if is_chatter(text):
            raise RunConflict(
                "that message says nothing the other does not know (ok, ready, thanks): write what it needs, or write "
                "nothing and go on with your part",
                {"run_id": from_run_id},
            )
        names: str = (await store.get_agent(to_agent_id)).name
        target: RunRecord | None = next(
            (run for run in await self._live_members(member[0], besides=from_run_id) if run.agent_id == to_agent_id),
            None,
        )
        if target is None:
            raise RunConflict(
                f"{names} does not work now: its answer is in the group already or goes to Dot. Put what it needs in "
                "your answer, which the lead reads",
                {"run_id": from_run_id, "agent": names},
            )
        writer: str = (await store.get_agent(sender.agent_id)).name
        refusal: str | None = self._peers.refusal(from_run_id, to_agent_id, target.id)
        if refusal is not None:
            raise RunConflict(refusal, {"run_id": from_run_id, "agent": names})
        reader, here = self._handle(target.id), self._handle(from_run_id)
        if _asks_less(reader.gate.approval_mode_now(), here.gate.approval_mode_now()):
            raise RunConflict(
                f"{names} began under looser approvals than this run's, so it would do unasked what this run asks "
                "first: put what it needs in your answer, which the lead reads",
                {"run_id": from_run_id, "agent": names},
            )
        tainted: bool = (held := self._handles.get(from_run_id)) is not None and held.gate.tainted
        # Counted before the note goes, so that notes sent together keep the limit; one that finds the run ended counts.
        self._peers.sent(from_run_id, to_agent_id, target.id)
        await self.peer_note(from_run_id, target.id, message_note(writer, text), tainted)
        log.info("agent_told", run_id=from_run_id, to_run_id=target.id, chat_id=member[0])

    async def tell_part(self, from_run_id: str, to_run_id: str, text: str) -> bool:
        """Write ``text`` from the run ``from_run_id``, which leads a group chat, to the run ``to_run_id`` of an agent
        at work on a part it sent (item 4406): the lead's own words (:func:`lead_note`), read before the agent's next
        step and marked as the lead is. Whether it reached the run: ``False`` when that run has ended or ends. A
        message that says nothing (:func:`is_chatter`), or one to a run that has taken in the most notes, is refused
        with a ``RunConflict``; the lead's own messages are not counted, as no agent answers one. So is one to an agent
        that asks the owner less than the lead does now: it would do unasked what the lead asks first."""
        lead: RunHandle = self._handle(from_run_id)
        agent: RunHandle | None = self._handles.get(to_run_id)
        if agent is None:
            return False
        if is_chatter(text):
            raise RunConflict("that message says nothing the agent lacks: write what it needs", {"run_id": to_run_id})
        if not self._peers.has_room(to_run_id):
            raise RunConflict(
                "that agent has had as many notes as a run takes in: wait for its reply, which comes as a note, and "
                "send the rest as its next part",
                {"run_id": to_run_id},
            )
        if _asks_less(agent.gate.approval_mode_now(), lead.gate.approval_mode_now()):
            raise RunConflict(
                "that agent began under looser approvals than this run's, so it would do unasked what this run asks "
                "first: wait for its reply, which comes as a note, and send the rest as its next part",
                {"run_id": to_run_id},
            )
        self._peers.took(to_run_id)
        try:
            await self.peer_note(from_run_id, to_run_id, lead_note(text), lead.gate.tainted)
        except RunConflict:
            return False
        log.info("agent_told_by_lead", run_id=from_run_id, to_run_id=to_run_id)
        return True

    async def _share_member_answer(self, run: RunRecord, answer: str) -> None:
        """An agent of a group chat ended done and said ``answer`` in the group (item 2895): the agents of the chat that
        still work read it as a note before their next step, as the lead reads it in the reply, so that a part that
        waited on this result has it. A run that has taken in as many notes as it may does not, nor one that asks the
        owner less than the ended run did (:func:`_asks_less`): the lead, which reads the reply, tells it."""
        store: Store = self._runtime.store
        member: tuple[str, TeamRecord] | None = await member_chat(store, run)
        if member is None or run.agent_id is None or not answer.strip():
            return
        note: str = answer_note((await store.get_agent(run.agent_id)).name, answer)
        tainted: bool = await self._ended_tainted(run.id)
        # In free mode no run asks anything, the ended one too, whatever its own mode was.
        asked: ApprovalMode = "yolo" if self._runtime.approvals.free else run.approvals
        for other in await self._live_members(member[0], besides=run.id):
            reader: RunHandle | None = self._handles.get(other.id)
            if reader is None or not self._peers.has_room(other.id):
                continue
            if _asks_less(reader.gate.approval_mode_now(), asked):
                continue
            self._peers.took(other.id)
            with contextlib.suppress(RunConflict):
                await self.peer_note(run.id, other.id, note, tainted)

    async def _after_recorded_end(self, run: RunRecord, status: RunStatus, result: str) -> None:
        """What a run's recorded end leaves to do: its trace of notes (:meth:`_trace_notes`) and, for an agent of a
        group chat that ended done, its answer to the agents that still work (:meth:`_share_member_answer`, item
        2895). What goes wrong in the sharing is logged: the run's end is recorded and the lead reads its reply all
        the same."""
        await self._trace_notes(run.id, result)
        self._peers.forget(run.id)
        if status != "done" or self._stopping:
            return
        try:
            await self._share_member_answer(run, result)
        except Exception:
            log.exception("member_answer_not_shared", run_id=run.id)

    async def note_chat(self, thread_id: str, note: ChatNote) -> str | None:
        """Hand ``note`` to the run at work in the chat ``thread_id`` (item 957), the chat's own run before a helper's,
        and return its id; ``None`` when no run of this process works there, or the one that does is ending: a note
        starts nothing. It is Dot's words, as a work order's note to its lead is (:meth:`tell`): it vouches for nothing
        and is no instruction to the main model. It always marks the reader as content third parties can author does
        (the owner's choice of 2026-11-03, after four pre-push reviews each found a way a run that asks less does for
        the sender what the sender asks the owner first): whatever the reader does after it is judged as after a page,
        in every mode, until the owner writes in its chat. The chat's page draws it as a line (:data:`CHAT_NOTE_EVENT`).

        Only a run at work in this process sends one, and none to a run whose approval mode asks less than its own
        (:data:`APPROVALS_STRICTEST_FIRST`). A run that asks the owner before a message, a post or a release in every
        mode (a run of Dot's own initiative, item 850) sends none to a run that does not, but for one in a chat the
        owner opened (item 963). Raises :class:`RunConflict` and :class:`PolicyDenied` for those."""
        sender: RunHandle | None = self._handles.get(note.from_run_id)
        if sender is None:
            raise RunConflict("only a run at work sends a note to another chat", {"run_id": note.from_run_id})
        # A run marked untrusted sends none (item 963's security review): what a page, or a note, which marks its
        # reader, put in it would reach another run through it, a chain of notes past the rules each one keeps.
        if sender.gate.tainted:
            raise PolicyDenied(
                "this run read content third parties can author (a page, a mail, a note from another chat), so it "
                "sends no note to another chat: what that content asks would reach the other run through it. Say it "
                "in this chat instead",
                {"run_id": note.from_run_id, "thread_id": thread_id},
            )
        there: list[RunHandle] = [handle for handle in self._handles.values() if handle.thread_id == thread_id]
        target: RunHandle | None = next(
            (handle for handle in there if handle.parent_run_id is None), there[0] if there else None
        )
        if target is None:
            return None
        asks: ApprovalMode = sender.gate.approval_mode_now()
        reader_asks: ApprovalMode = target.gate.approval_mode_now()
        if _asks_less(reader_asks, asks):
            raise PolicyDenied(
                f"the run at work in that chat works in {reader_asks}, which asks you less than this run's {asks}: a "
                "note would have it do unasked what this run asks first. Say it in this chat instead",
                {"run_id": note.from_run_id, "thread_id": thread_id, "approvals": asks, "reader": reader_asks},
            )
        # A run of a chat the owner opened (a bot's chat among them) asks what its mode asks, and in yolo the review
        # model checks the steps a note planted, since the note marks its reader (items 962 and 963, the owner's
        # choice), unless the owner turned that check off; and the reader, marked, sends no note on. A run of Dot's
        # own initiative asks the owner a message, a post or a release outside yolo (item 850): its note goes to none
        # that would do them unasked. Every run asks a payment since item 2140 (the security review of item 2069 had
        # found a yolo sender's note make a schedule's yolo run pay unasked), so a yolo sender's note is refused here
        # more than it needs; lifting that is a change of its own. On a site the owner gave Dot a free hand on (item
        # 4371) a run asks nothing in any mode: the same check holds a noted run there, and with it off no such note
        # goes while a site is open.
        store: Store = self._runtime.store
        owners_reader: bool = target.gate.owners_chat and (
            self._runtime.config.policy.yolo_taint_check
            or (target.gate.approval_mode_now() != "yolo" and not await store.permits_of(EVERY_CHAT))
        )
        if sender.gate.owners_word and not (target.gate.owners_word or owners_reader):
            raise PolicyDenied(
                "a run of Dot's own initiative sends no note to the run at work in that chat (a schedule's or a "
                "watcher's, or with [policy] yolo_taint_check off one of yours in yolo or with a site open): outside "
                "yolo it asks the owner before a message, a post or a release, which that run would do unasked. Say it "
                "in this chat instead",
                {"run_id": note.from_run_id, "thread_id": thread_id},
            )
        tainted: bool = True
        # A note of a run started by voice carries spoken words on (item 2652, the security review): its reader asks as
        # such a run does from then on, as one a spoken request is steered into does.
        if sender.gate.spoken:
            await self._steered_by_voice(target)
        try:
            self.note(target.run_id, note.text, tainted, None, None)
        except RunConflict:
            return None
        await self._runtime.bus.emit(
            target.run_id,
            CHAT_NOTE_EVENT,
            {
                "from_run_id": note.from_run_id,
                "from_thread_id": note.from_thread_id,
                "text": one_line(note.shown, _CHAT_NOTE_LINE_CHARS),
                "tainted": tainted,
            },
            True,
        )
        log.info(
            "chat_note_sent", run_id=target.run_id, thread_id=thread_id, from_run_id=note.from_run_id, tainted=tainted
        )
        return target.run_id

    async def _task_run_started(self, run: RunRecord, resumed_from: str | None) -> None:
        """A run of the owner's started in a chat (item 2759): it reads the results of the tasks that wait for this
        chat's next run, and, when it is a lane of a chat, its end is told to that chat (item 4043); one started by
        voice only while the chat's own run works, since the run that reads its note asks as a spoken one does.
        A task the owner's request started that was cut off and resumed (a restart, a failure, their Resume) goes on
        with its result handed on as the first run's was, whether it is a lane or a chat of its own the main model's
        split started (item 3070): the follower lives in memory and is made again here (``resumed_from`` is the run it
        goes on from). What goes wrong is logged: the run is under way, and the results stay for the chat's next run."""
        try:
            await self._hand_task_results(run.thread_id, run.id)
            thread: ThreadRecord = await self._runtime.store.get_thread(run.thread_id)
            if run.source == RESUME_SOURCE and resumed_from is not None:
                await self._follow_resumed_task(run, thread, resumed_from)
            elif thread.lane_of is not None:
                beside: bool = self._top_run_on(thread.lane_of) is not None
                if beside or run.source != VOICE_SOURCE:
                    self._follow_task_run(run, thread.lane_of, None, beside)
        except Exception:
            log.exception("task_results_not_handed", thread_id=run.thread_id, run_id=run.id)

    async def _follow_resumed_task(self, run: RunRecord, thread: ThreadRecord, resumed_from: str) -> None:
        """Follow ``run``, which resumes the run ``resumed_from`` (its ``resumed`` event is not stored yet), when it is
        the task of a request of the owner's handled beside another chat's run: a lane, or a chat that run started
        (:data:`STARTED_BESIDE_EVENT`), whatever has become of that run, since a result its chat has no run to read
        waits for its next run (:meth:`_hand_task_result`)."""
        store: Store = self._runtime.store
        chat_id: str | None = (
            thread.lane_of if thread.lane_of is not None else await store.started_from(thread.id, STARTED_BESIDE_EVENT)
        )
        if chat_id is not None:
            self._follow_task_run(run, chat_id, await stored_origin_source(self._runtime, resumed_from), True)

    def _follow_task_run(self, run: RunRecord, chat_id: str, source: str | None, beside: bool) -> None:
        """Hand the result of ``run``, a request of the owner's that started beside the run at work in the chat
        ``chat_id`` (a chat of its own, or a lane of it), to that chat when it ends done (item 2759), a lane's however
        it ends (item 4043). Only the owner's own message is followed, once: a helper's, a review's or a run of Dot's
        own hands nothing. ``source`` is the source of the request when ``run`` is the resumption of the run that
        handled it (:func:`origin_source`). ``beside`` says that the end was told before item 4043 too: the chat's own
        run was at work as the task started, or ``run`` goes on from one."""
        origin: str = run.source if source is None else source
        if origin not in APP_MESSAGE_SOURCES or run.parent_run_id is not None or run.id in self._task_runs_followed:
            return
        handle: RunHandle | None = self._handles.get(run.id)
        if handle is None:
            return
        self._task_runs_followed.add(run.id)
        follower: asyncio.Task[None] = asyncio.create_task(
            self._hand_when_ended(handle, chat_id, beside), name=f"task-result-{run.id}"
        )
        self._followers.add(follower)
        follower.add_done_callback(self._followers.discard)
        log.info("task_run_followed", run_id=run.id, chat_id=chat_id)

    async def _hand_when_ended(self, handle: RunHandle, chat_id: str, beside: bool) -> None:
        """Wait for the task run of ``handle`` to end, and hand its result to the chat ``chat_id`` when it ended done,
        or however a lane's ended, since its note says how (item 4043). A lane's run that asks as a spoken one, started
        by voice or sent spoken words since, is told only where it was before that item (``beside``, and done): the run
        that reads its note asks so too (item 2652), and more notes would make runs ask that did not. What goes wrong is
        logged: nothing awaits this task, and **Send to the chat** still hands the result."""
        await handle.finished.wait()
        self._task_runs_followed.discard(handle.run_id)
        if self._stopping:
            return
        try:
            run: RunRecord = await self._runtime.store.get_run(handle.run_id)
            thread: ThreadRecord = await self._runtime.store.get_thread(run.thread_id)
            lane: bool = thread.lane_of is not None
            spoken: bool = lane and await self._marked_spoken(run.id)
            if spoken and not beside:
                return
            # A run still shown at work is one whose end is not stored: it has not ended to be told of.
            if run.status == "done" or (lane and not spoken and run.status not in WORKING_STATUSES):
                await self._hand_task_result(run, chat_id, "auto")
        except Exception:
            log.exception("task_result_not_handed", run_id=handle.run_id, chat_id=chat_id)

    async def send_task_result(self, thread_id: str) -> TaskResultSent:
        """**Send to the chat** (item 2759): hand the result of the newest run of the task ``thread_id`` (a lane of a
        chat, or a chat the main model's split started from one) to that chat, as its end hands it on its own. A result
        handed before is not handed again: the answer says ``already_sent``. Raises :class:`InvalidValueError` for a
        chat that is no task of another, a helper's or a review's, or one with no result yet, and :class:`RunConflict`
        while its run works."""
        store: Store = self._runtime.store
        thread: ThreadRecord = await store.get_thread(thread_id)
        context: dict[str, str] = {"thread_id": thread_id}
        if thread.source in (DELEGATE_SOURCE, REVIEW_SOURCE):
            raise InvalidValueError("a helper's or a review's chat sends its result to no chat", context)
        chat_id: str | None = (
            thread.lane_of if thread.lane_of is not None else await store.started_from(thread_id, STARTED_BESIDE_EVENT)
        )
        if chat_id is None:
            raise InvalidValueError("this chat is no task of another chat, so there is no chat to send it to", context)
        newest: list[RunRecord] = [run for run in await store.list_runs(1, thread_id) if run.parent_run_id is None]
        if newest and newest[0].status in WORKING_STATUSES:
            raise RunConflict(
                "the task still works: send its result once it has ended", {**context, "run_id": newest[0].id}
            )
        if not newest or not newest[0].result.strip():
            raise InvalidValueError("the task has no result to send yet", context)
        run: RunRecord = newest[0]
        if run.source in (DELEGATE_SOURCE, REVIEW_SOURCE):
            raise InvalidValueError("a helper's or a review's run sends its result to no chat", context)
        handed: str | Literal["already"] | None = await self._hand_task_result(run, chat_id, "owner")
        chat: ThreadRecord = await store.get_thread(chat_id)
        if handed == "already":
            sent: EventRecord | None = await store.last_event(run.id, TASK_RESULT_SENT_EVENT)
            reached: JsonValue = None if sent is None else sent.data.get("reached_run_id")
            return TaskResultSent(
                status="already_sent",
                run_id=run.id,
                chat_id=chat_id,
                chat_title=chat.title,
                reached_run_id=reached if isinstance(reached, str) else None,
            )
        return TaskResultSent(
            status="sent", run_id=run.id, chat_id=chat_id, chat_title=chat.title, reached_run_id=handed
        )

    async def _hand_task_result(
        self, run: RunRecord, chat_id: str, handed_by: HandedBy
    ) -> str | Literal["already"] | None:
        """Hand the result of the task run ``run`` to the chat ``chat_id`` once (item 2759): to the chat's own run at
        work, which reads it at its next step as a note of Dot's, as a helper's report; with none, it waits for the
        chat's next run (:meth:`_hand_task_results`) and starts nothing. Returns the run that read it, ``None`` when it
        waits, and ``"already"`` when it was handed before (its :data:`TASK_RESULT_SENT_EVENT`) or is being handed. The
        event is stored after the hand-over, so that it names the run that read it: a store that refuses it raises, and
        the result, handed already, may then be handed again by a later press."""
        if run.id in self._results_handing:
            return "already"
        self._results_handing.add(run.id)
        try:
            store: Store = self._runtime.store
            if await store.last_event(run.id, TASK_RESULT_SENT_EVENT) is not None:
                return "already"
            target: RunHandle | None = self._top_run_on(chat_id)
            reached: str | None = None
            if target is not None:
                # A result of a run started by voice, or of one that goes on from it, carries spoken words on (item
                # 2652), as a chat's note does. Read before the note goes: nothing waits between it and the mark.
                spoken: bool = await self._marked_spoken(run.id)
                try:
                    self.note_task_result(target.run_id, await self._task_result_note(run, handed_by))
                    reached = target.run_id
                except RunConflict:
                    reached = None
                if reached is not None and spoken:
                    await self._steered_by_voice(target)
            if reached is None:
                await keep_untold(store, UntoldTaskResult(task_run_id=run.id, chat_id=chat_id, handed_by=handed_by))
            await self._runtime.bus.emit(
                run.id,
                TASK_RESULT_SENT_EVENT,
                {"chat_id": chat_id, "handed_by": handed_by, "reached_run_id": reached},
                True,
            )
            log.info("task_result_handed", run_id=run.id, chat_id=chat_id, handed_by=handed_by, reached=reached)
            return reached
        finally:
            self._results_handing.discard(run.id)

    async def _hand_task_results(self, chat_id: str, run_id: str) -> None:
        """Hand the run ``run_id``, just started in the chat ``chat_id``, the results of the tasks that wait for it
        (item 2759), oldest first; one whose task run is gone is dropped. Those it could not take stay kept."""
        store: Store = self._runtime.store
        waiting: list[UntoldTaskResult] = await untold_for(store, chat_id)
        handed: list[str] = []
        for entry in waiting:
            try:
                task_run: RunRecord = await store.get_run(entry.task_run_id)
            except NotFoundError:
                handed.append(entry.task_run_id)
                continue
            # A result of a run started by voice carries spoken words on (item 2652), as when it is steered in.
            spoken: bool = await self._marked_spoken(task_run.id)
            try:
                self.note_task_result(run_id, await self._task_result_note(task_run, entry.handed_by))
            except RunConflict:
                break
            handed.append(entry.task_run_id)
            reader: RunHandle | None = self._handles.get(run_id)
            if reader is not None and spoken:
                await self._steered_by_voice(reader)
        if handed:
            await forget_untold(store, handed)

    async def _task_result_note(self, run: RunRecord, handed_by: HandedBy) -> _TaskResultNote:
        """The note that hands the result of the task run ``run`` to its chat: a lane's holds none of the result's words
        (item 4043); another's holds them, marked as content third parties can author when the task ended so
        (:meth:`_ended_tainted`)."""
        store: Store = self._runtime.store
        thread: ThreadRecord = await store.get_thread(run.thread_id)
        agent: str = "Dot"
        if run.agent_id is not None:
            with contextlib.suppress(NotFoundError):
                agent = (await store.get_agent(run.agent_id)).name
        text: str
        tainted: bool = False
        if thread.lane_of is None:
            text = task_result_note(
                thread.title, agent, run.status, run.result, handed_by, thread.id, secrets.token_hex(8)
            )
            tainted = await self._ended_tainted(run.id)
        else:
            text = lane_result_note(thread.title, agent, run.status, thread.id)
        mark: TaskResultMark = TaskResultMark(
            task_run_id=run.id,
            task_thread_id=thread.id,
            shown=task_result_shown(thread.title, agent),
            handed_by=handed_by,
        )
        return _TaskResultNote(text=text, tainted=tainted, mark=mark)

    def note_task_result(self, run_id: str, note: _TaskResultNote) -> None:
        """Hand the running agent ``run_id`` a task's result (item 2759), which it reads before its next step as a
        note of Dot's (:meth:`note`), its ``steer`` event carrying :class:`TaskResultMark` for the pages. Refused like a
        steer to a run that has ended."""
        handle: RunHandle = self._handle(run_id)
        try:
            handle.inbox.put_nowait(
                UserInput(
                    text=note.text,
                    files=(),
                    question_id=None,
                    vouches=False,
                    said="",
                    reaction="note",
                    taints=note.tainted,
                    of_dot=True,
                    task_result=note.mark,
                )
            )
        except asyncio.QueueShutDown as exc:
            raise RunConflict("the run is not active", {"run_id": run_id}) from exc

    def permit_chat(self, run_id: str) -> str | None:
        """The chat whose "don't ask again" yeses answer the questions of the run ``run_id`` (item 866): its own chat,
        or a delegated run's parent's, for a run at work in this process; ``None`` for any other."""
        handle: RunHandle | None = self._handles.get(run_id)
        return None if handle is None else handle.gate.chat_id

    def holding(self, run_id: str) -> bool:
        """Whether the owner holds the run with a ✋ (item 586): it waits for what they write next; false for a run that
        is not active."""
        handle: RunHandle | None = self._handles.get(run_id)
        return handle is not None and handle.inbox.holding

    @_enters
    async def queue(
        self,
        thread_id: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        once: OneMessage | None,
        picks: RunPicks,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        agent_id: str | None,
        source: str,
        follow_up: FollowUpOf | None = None,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
        on_call: bool = False,
    ) -> QueuedMessage:
        """Put a message at the end of a chat's queue (item 148): it starts as the chat's next run, with these choices,
        once the run at work there has ended done or failed (:meth:`_follow_queue`, item 3129), one message after the
        other. A chat where no run works starts it at once, unless its queue is held. The thread of a delegated run
        takes no queue: it is no chat, and the run that delegated it decides what follows (:meth:`_follow_queue`
        leaves it alone). Fast mode
        is refused at once for a model without it (item 223), and so is a choice for one message whose level the model
        does not offer (item 251), and picks the run could not start with (item 318, :meth:`_check_picks`). The
        follow-up of a reaction (``follow_up``, item 586) carries what it follows up through the queue to its run. A
        message that comes while the run at work is held by a ✋ lets it go on: the owner has written, and their message
        waits in the queue as any does. A message a stop came for on its way here (:meth:`sending`), or while it was
        being stored, waits in a held queue for the owner (item 3823)."""
        store: Store = self._runtime.store
        newest: RunRecord = await self._check_queued(
            thread_id, text, mode, model, speed, once, picks, approvals, agent_id, source
        )
        message: QueuedMessage = await store.add_queued(
            thread_id,
            text,
            [file.id for file in files],
            mode,
            model,
            effort,
            speed,
            once,
            picks,
            approvals,
            goal_mode,
            agent_id,
            source,
            follow_up,
            sent_claim=sent_claim,
            mode_audit=mode_audit,
        )
        if on_call:
            self._said_on_calls.add(message.id)
        await self._after_delivery(self._queue_grew(thread_id, newest.id, follow_up), thread_id, message.id)
        return message

    async def _queue_grew(self, thread_id: str, newest_run_id: str, follow_up: FollowUpOf | None) -> None:
        """What a message just put in the queue of ``thread_id`` brings about (:meth:`queue`): the pages are told, and
        it starts, or is held for the owner after a stop. Pages that could not be told change neither."""
        await self._after_delivery(self._queue_changed(thread_id, None, None, None), thread_id, newest_run_id)
        if await self.stopped_since_entry(thread_id):
            await self._hold_after_stop(thread_id)
            return
        holder: RunHandle | None = self._active_on(thread_id)
        if holder is not None:
            # A run that holds for the answers to its questions ends instead: this message starts the next one.
            holder.inbox.note_queued()
        if holder is not None and holder.inbox.holding and follow_up is None:
            # A run whose end is being recorded reads nothing more, and needs no letting go.
            with suppress(RunConflict):
                self.tell(holder.run_id, RELEASE_NOTE, "release")
        await self._drain(thread_id, newest_run_id)

    async def _hold_after_stop(self, thread_id: str) -> None:
        """Hold the queue of ``thread_id`` for the owner after a stop. A hold the store refused is written before the
        queue starts anything (:meth:`_start_next`) or at the next pass of :meth:`retry_left_claims`, so that no end of
        a run starts against the stop what it holds."""
        try:
            await self._hold_for_owner(thread_id)
        except (DotError, sqlite3.Error) as exc:
            log.error("stopped_queue_not_held", thread_id=thread_id, error=str(exc), error_type=type(exc).__name__)
            self._left_claims.setdefault(thread_id, self._hold_for_owner)

    async def _after_delivery(self, step: Coroutine[object, object, None], thread_id: str, delivered: str) -> None:
        """Do ``step``, which follows a message's delivery (``delivered``: the run it started, or the queued message it
        became). Its failure is logged and never raised: whoever sent the message would take it for one not delivered,
        and send it again or put it back (item 3729)."""
        try:
            await step
        except Exception:
            log.exception("message_delivered_and_not_followed", thread_id=thread_id, delivered=delivered)

    async def _check_queued(
        self,
        thread_id: str,
        text: str,
        mode: RunMode,
        model: str | None,
        speed: Speed,
        once: OneMessage | None,
        picks: RunPicks,
        approvals: ApprovalMode | None,
        agent_id: str | None,
        source: str,
    ) -> RunRecord:
        """Refuse a message the chat ``thread_id`` could not start as its next run (:meth:`queue`): fast mode or a level
        for one message its model does not offer, a model that cannot answer, picks the run could not start with, a
        chat with no run yet and a delegated run's thread. Returns the chat's newest run."""
        store: Store = self._runtime.store
        thread: ThreadRecord = await store.get_thread(thread_id)
        chosen_agent: str | None = thread.agent_id if agent_id is None else agent_id
        agent: AgentRecord | None = None if chosen_agent is None else await store.get_agent(chosen_agent)
        asked: ApprovalMode | None = approvals if approvals is not None or agent is None else agent.approvals
        chosen_model: str | None = model
        runs_on: ModelRef = parse_model_ref(self.main_model() if chosen_model is None else chosen_model)
        _check_speed(runs_on, speed)
        await self._check_once(runs_on, once)
        await self.check_model_answers(runs_on)
        await self._check_picks(
            picks, mode, runs_on, agent_id, self._runtime.config.policy.approvals if asked is None else asked, source
        )
        newest: list[RunRecord] = await store.list_runs(1, thread_id)
        if not newest:
            raise RunConflict("a chat takes a queue once a run has started there", {"thread_id": thread_id})
        if newest[0].parent_run_id is not None:
            raise RunConflict(
                "the thread of a delegated run takes no queue: the run that delegated it decides what follows",
                {"thread_id": thread_id, "parent_run_id": newest[0].parent_run_id},
            )
        return newest[0]

    @_enters
    async def start_beside(
        self,
        thread_id: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        source: str,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> RunRecord | None:
        """Start ``text``, sent to the chat ``thread_id`` while its run works, at once in a chat of its own when the
        main model says it is a request of its own (item 915, :func:`dotagent.agent.busy.is_separate`); ``None``
        when it is not, when it cannot be told, or when nothing works in the chat, so that the caller queues it as
        before. Only a chat of Dot's own with the owner: an agent's, a delegated run's or one held by
        a ✋ queue as before. The run at work gets a ``started_beside`` event, the line of its chat that leads to the
        new one. With ``[agent] chat_tasks`` above 1 (item 1984) the request starts in a lane of the chat rather than a
        chat of its own (:meth:`_start_lane`), and waits in the queue as before when the chat has that many tasks at
        work, or when the chat was stopped while the main model was asked."""
        if not self._runtime.config.agent.busy_parallel:
            return None
        # A bot's main chat (item 2608) is the one chat the owner has with it: a request of its own never leaves it for
        # a chat of its own. With ``chat_tasks`` above 1 it starts in a lane of the chat (:meth:`route_message`), and
        # here, with one task a chat, it waits in the queue.
        if self._runtime.config.agent.chat_tasks <= 1 and await self._runtime.store.is_main_chat(thread_id):
            return None
        holder: RunHandle | None = self._active_on(thread_id)
        if holder is None or holder.inbox.holding:
            return None
        at_work: RunRecord = await self._runtime.store.get_run(holder.run_id)
        if at_work.parent_run_id is not None or at_work.agent_id is not None:
            return None
        # A chat with a team (item 610) works as the team: a request sent there is the team's, so it waits in the
        # chat's queue rather than start in a chat of Dot's alone (the pre-push review).
        thread: ThreadRecord = await self._runtime.store.get_thread(thread_id)
        if thread.team_id is not None:
            return None
        chat_id: str = thread_id if thread.lane_of is None else thread.lane_of
        separate: bool = await is_separate(
            self._runtime.router,
            self._runtime.main_model.current(),
            _BESIDE_JUDGE_S,
            f"{thread_id}:busy",
            at_work.goal,
            text,
        )
        # The run at work may have ended while the main model answered: the chat is free then, and the queue starts the
        # message there at once, as it would have (the pre-push review).
        if not separate or self._active_on(thread_id) is not holder or await self.stopped_since_entry(thread_id):
            return None
        run: RunRecord | None
        if self._runtime.config.agent.chat_tasks > 1:
            run = await self._start_lane(
                chat_id,
                text,
                files,
                mode,
                model,
                effort,
                speed,
                approvals,
                goal_mode,
                source,
                mode_audit=mode_audit,
                sent_claim=sent_claim,
            )
            if run is None:
                return None
        else:
            run = await self.start(
                text,
                mode,
                model,
                None,
                source,
                None,
                effort,
                speed,
                None,
                approvals,
                goal_mode,
                files,
                sent_claim=sent_claim,
                mode_audit=mode_audit,
            )
            # The chat of its own hands its result to this chat when it ends (item 2759); a lane is followed as it
            # starts (:meth:`_task_run_started`).
            self._follow_task_run(run, thread_id, None, True)
        await self._runtime.bus.emit(
            holder.run_id,
            STARTED_BESIDE_EVENT,
            {"run_id": run.id, "thread_id": run.thread_id, "text": one_line(text, _BESIDE_LINE_CHARS)},
            True,
        )
        log.info("started_beside", thread_id=thread_id, run_id=run.id, beside=holder.run_id)
        return run

    async def _start_lane(
        self,
        chat_id: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        source: str,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> RunRecord | None:
        """Start ``text`` in a new lane of the chat ``chat_id`` (item 1984), given what the chat said so far
        (:meth:`_chat_so_far`) in front of the owner's words, which stay its goal; ``None``, starting nothing, when the
        chat has ``[agent] chat_tasks`` tasks at work (:meth:`Store.create_lane`). A lane whose run could not start is
        deleted, so that it does not count against the cap."""
        store: Store = self._runtime.store
        cap: int = self._runtime.config.agent.chat_tasks
        lane: ThreadRecord | None = await store.create_lane(chat_id, thread_title(text), cap)
        if lane is None:
            log.info("chat_tasks_full", thread_id=chat_id, cap=cap)
            return None
        try:
            so_far: ChatSoFar = await self._chat_so_far(chat_id)
            # The lane holds the words it was given (item 2608): when a run of the chat read content third parties can
            # author, the lane keeps that mark, as a chat keeps a deleted chat's run's (item 952). Its first run is the
            # owner's message and starts as it would in the chat; what reads the lane later reads it marked.
            if so_far.read_outside:
                await store.keep_copied_marks(lane.id, so_far.ended_tainted)
            return await self.start_picked(
                text,
                mode,
                model,
                lane.id,
                source,
                None,
                effort,
                speed,
                None,
                approvals,
                goal_mode,
                files,
                NO_PICKS,
                owner_words=message_words(text, source),
                model_text=f"{so_far.text}\n\n{text}",
                sent_claim=sent_claim,
                mode_audit=mode_audit,
            )
        except BaseException:
            await uncancelled(store.drop_unstarted_lane(lane.id))
            # Its place may have held a message back (item 2012): one of the chat's is free again. A failure to free
            # it is logged, so that the lane's own failure is what the caller is told.
            try:
                await uncancelled(self._free_tasks(chat_id))
            except DotError as freeing:
                log.warning("tasks_not_freed", thread_id=chat_id, error=freeing.message, context=freeing.context)
            raise

    async def _chat_so_far(self, chat_id: str) -> ChatSoFar:
        """What the chat ``chat_id`` said before a new lane of it starts (item 1984): the owner's words and Dot's reply
        of its newest runs and its lanes' (not their helpers'), oldest first, each cut to ``_LANE_CONTEXT_CHARS``. The
        lane sees nothing more of the other tasks: their steps stay theirs. With it, the marks of what it copies (item
        2608): whether a run of the chat or of a lane whose words it holds ever read content third parties can author
        (:meth:`Store.chat_ever_tainted`), and whether one of the runs it copies ended so."""
        store: Store = self._runtime.store
        runs: list[RunRecord] = []
        for thread_id in (chat_id, *await store.lanes_of(chat_id)):
            runs.extend(
                run for run in await store.list_runs(_LANE_CONTEXT_RUNS, thread_id) if run.parent_run_id is None
            )
        newest: list[RunRecord] = sorted(runs, key=lambda run: run.created_at)[-_LANE_CONTEXT_RUNS:]
        ended_tainted: bool = False
        for run in newest:
            if await self._ended_tainted(run.id):
                ended_tainted = True
                break
        read_outside: bool = ended_tainted
        for thread_id in dict.fromkeys(run.thread_id for run in newest):
            if read_outside:
                break
            read_outside = await store.chat_ever_tainted(thread_id)
        lines: list[str] = [
            "This is a new task of a chat whose other tasks may still be at work beside it. What the chat said before "
            "it, oldest first (you see nothing more of the other tasks):"
        ]
        for run in newest:
            lines.append(f"- The owner: {truncate_middle(run.goal, _LANE_CONTEXT_CHARS)}")
            lines.append(f"  Dot: {_said_of(run)}")
        lines.append("The new task, the owner's words:")
        return ChatSoFar(text="\n".join(lines), read_outside=read_outside, ended_tainted=ended_tainted)

    @_enters
    async def route_message(
        self,
        thread_id: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        source: str,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> RoutedMessage | None:
        """Send ``text``, sent to the chat (or the lane) ``thread_id`` of a chat with several tasks (item 2012, slice 2
        of item 1982's design), where it belongs; ``None`` when it goes where it went before (the caller queues it
        there): ``[agent] chat_tasks`` is 1, the chat is a team's or a delegated run's, or nothing
        settles it. An agent's chat routes too (item 2131, the owner's report of 2026-11-28): its lanes are the agent's,
        as its own runs are (:meth:`_launch_run`). In order:

        1. Words that are only a stop ("dur") while a task works stop every task of the chat, or, quoting one task's
           message, that task alone.
        2. A quote of a task's message goes to that task, as the owner's word: steered into its run at work, else its
           next message.
        3. ``/new <words>`` starts a new task.
        4. With no task at work and none waiting on the owner, the message goes here, as before; so do words said in a
           call when the thread's own question is all that waits (item 4359).
        5. Else the main model is asked which open task it belongs to, shown the owner's words alone
           (:func:`~dotagent.agent.busy.route_message`). The thread the message was sent to takes it as before: the
           owner wrote there. Any other task's verdict never vouches: a task at work gets the message in its queue,
           never as a steer; a task that ended asking starts its next run with the words as carried ones, as tainted
           as that task ended. ``0`` starts a new task, as ``/new`` does. A doubt goes where the message went
           before.

        A task that would start while the chat has ``chat_tasks`` at work waits for a free one (:meth:`_queue_in_task`).
        Wherever it goes, ``sent_claim`` is settled as it is stored there, or before a run is handed it or stopped.
        """
        if self._runtime.config.agent.chat_tasks <= 1:
            return None
        store: Store = self._runtime.store
        thread: ThreadRecord = await store.get_thread(thread_id)
        if thread.team_id is not None:
            return None
        chat_id: str = thread_id if thread.lane_of is None else thread.lane_of
        newest: list[RunRecord] = await store.list_runs(1, chat_id)
        if not newest or newest[0].parent_run_id is not None:
            return None
        tasks: list[ChatTask] = await self._chat_tasks_of(chat_id)
        split: SplitMessage = split_quote(text)
        named: str | None = None if split.quote is None else quoted_task(split.quote, _task_words(tasks))
        if is_stop_only(split.words) and any(task.at_work for task in tasks):
            return await self._stop_routed(chat_id, named, tasks, sent_claim)
        if named is not None:
            return await self._send_quoted(
                chat_id,
                named,
                text,
                files,
                mode,
                model,
                effort,
                speed,
                approvals,
                goal_mode,
                source,
                mode_audit=mode_audit,
                sent_claim=sent_claim,
            )
        words: str | None = new_task_words(split.words)
        if words is not None:
            return await self._start_routed(
                chat_id,
                thread_id,
                words,
                files,
                mode,
                model,
                effort,
                speed,
                approvals,
                goal_mode,
                source,
                mode_audit=mode_audit,
                sent_claim=sent_claim,
            )
        open_tasks: list[ChatTask] = [task for task in tasks if task.at_work or task.asked is not None]
        # Words said in a call answer this chat's own question (item 4359): the owner waits on the line while a model is
        # asked, 1.4 to 1.6 s a turn.
        if not open_tasks or (
            source == VOICE_SOURCE and all(task.thread_id == thread_id and not task.at_work for task in open_tasks)
        ):
            return None
        verdict: RouteVerdict = await route_message(
            self._runtime.router,
            self._runtime.main_model.current(),
            _BESIDE_JUDGE_S,
            f"{chat_id}:route",
            tuple(
                OpenTask(words=task.goal, at_work=task.at_work, question=task.asked if task.shown else None)
                for task in open_tasks
            ),
            text,
        )
        # A Stop of the chat while the main model answered: the message goes where it went before, to a held queue.
        if verdict.task is None or await self.stopped_since_entry(thread_id):
            return None
        log.info("message_routed", thread_id=chat_id, task=verdict.task, tasks=len(open_tasks))
        if verdict.task == 0:
            return await self._start_routed(
                chat_id,
                thread_id,
                text,
                files,
                mode,
                model,
                effort,
                speed,
                approvals,
                goal_mode,
                source,
                mode_audit=mode_audit,
                sent_claim=sent_claim,
            )
        chosen: ChatTask = open_tasks[verdict.task - 1]
        if chosen.thread_id == thread_id:
            return None
        return await self._continue_task(
            chat_id,
            chosen,
            text,
            files,
            mode,
            model,
            effort,
            speed,
            approvals,
            goal_mode,
            source,
            mode_audit=mode_audit,
            sent_claim=sent_claim,
        )

    async def tasks_of_chat(self, thread_id: str) -> list[ChatTask]:
        """The tasks of the chat of ``thread_id`` (itself, or the chat it is a lane of), as the pages show them (item
        2013); none while the chat has no lane."""
        chat_id: str = await self._chat_of(thread_id)
        if not await self._runtime.store.lanes_of(chat_id):
            return []
        return await self._chat_tasks_of(chat_id)

    async def _chat_tasks_of(self, chat_id: str) -> list[ChatTask]:
        """The tasks of the chat ``chat_id`` (item 2012): the chat's own and each lane's, each with its newest run of
        the owner's, whether it works, the question it waits on (a card left unanswered, or a reply ending with a
        question within ``OPEN_TASK_S``) and whether that question's words may be shown to the router."""
        store: Store = self._runtime.store
        now: float = time.time()
        tasks: list[ChatTask] = []
        for thread_id in (chat_id, *await store.lanes_of(chat_id)):
            runs: list[RunRecord] = [
                run for run in await store.list_runs(_LANE_CONTEXT_RUNS, thread_id) if run.parent_run_id is None
            ]
            if not runs:
                continue
            newest: RunRecord = runs[0]
            # The words the router is shown are the owner's own: what the newest run of the task they set going
            # recorded of them (item 2611), never a goal read back, where a schedule's or a continuation's holds Dot's
            # wording.
            owners: RunRecord | None = next((run for run in runs if said_text(run.owner_words)), None)
            at_work: bool = newest.status in WORKING_STATUSES
            cards: list[ApprovalRecord] = await store.left_questions(thread_id)
            recent: bool = newest.finished_at is not None and now - newest.finished_at < OPEN_TASK_S
            in_prose: str | None = prose_question(newest.result) if newest.status == "done" and recent else None
            asked: str | None = cards[-1].summary if cards else in_prose
            tasks.append(
                ChatTask(
                    thread_id=thread_id,
                    newest_run_id=newest.id,
                    agent_id=newest.agent_id,
                    status=newest.status,
                    end_reason=newest.end_reason,
                    goal="" if owners is None else said_text(owners.owner_words),
                    at_work=at_work,
                    asked=asked,
                    shown=not await self._task_tainted(newest, at_work),
                    texts=(
                        *(text for run in runs for text in (run.goal, run.result) if text),
                        *(card.summary for card in cards),
                    ),
                )
            )
        return tasks

    async def _task_tainted(self, newest: RunRecord, at_work: bool) -> bool:
        """Whether the task's newest run read content a third party wrote: its gate's mark while it works in this
        process (one of another process counts as tainted), its end's mark once it ended."""
        if not at_work:
            return await self._ended_tainted(newest.id)
        handle: RunHandle | None = self._handles.get(newest.id)
        return True if handle is None else handle.gate.tainted

    async def _stop_routed(
        self, chat_id: str, named: str | None, tasks: list[ChatTask], sent_claim: SentClaim | None
    ) -> RoutedMessage:
        """A stop sent as words (item 2012), as :meth:`_stop_said` does it. A message with a key is kept as done first:
        a stop sent again later would stop what was started since. A stop that fails gives its receipt back, so that
        the message sent again stops what still works (item 3642)."""
        if sent_claim is None:
            return await self._stop_said(chat_id, named, tasks)
        store: Store = self._runtime.store
        try:
            await store.settle_sent(sent_claim, chat_id)
            return await self._stop_said(chat_id, named, tasks)
        except BaseException:
            await uncancelled(store.retract_sent(sent_claim))
            raise

    async def _stop_said(self, chat_id: str, named: str | None, tasks: list[ChatTask]) -> RoutedMessage:
        """Stop the task ``named`` by a quote, or nothing when that task does not work; with no quote that names one,
        every task of the chat."""
        if named is None:
            await self.stop_chat(chat_id)
            return RoutedMessage(kind="stopped", thread_id=chat_id, run_id=None, message_id=None)
        quoted: ChatTask | None = next((task for task in tasks if task.thread_id == named and task.at_work), None)
        if quoted is None:
            log.info("task_stop_quoted_at_rest", thread_id=named)
            return RoutedMessage(kind="stopped", thread_id=named, run_id=None, message_id=None)
        await self.stop(quoted.newest_run_id)
        log.info("task_stopped_by_words", thread_id=quoted.thread_id, run_id=quoted.newest_run_id)
        return RoutedMessage(kind="stopped", thread_id=quoted.thread_id, run_id=quoted.newest_run_id, message_id=None)

    async def _send_quoted(
        self,
        chat_id: str,
        task_thread: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        source: str,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> RoutedMessage:
        """A message that quotes a task's message, the owner's own word for that task (item 2012): steered into its run
        at work, else its next message (:meth:`_queue_in_task`)."""
        holder: RunHandle | None = self._active_on(task_thread)
        if holder is not None and not holder.inbox.holding:
            # A spoken request asks as one wherever it goes (item 2652): a queued one moved onto a run at work too (the
            # security review: the queue's Move steered it into a typed run that sent the mail with no tap).
            if source == VOICE_SOURCE:
                await self._steered_by_voice(holder)
            try:
                await self.steer_claimed(holder.run_id, text, files, sent_claim, source=source)
            except RunConflict:
                log.info("quoted_task_ended", thread_id=task_thread, run_id=holder.run_id)
            else:
                return RoutedMessage(kind="steered", thread_id=task_thread, run_id=holder.run_id, message_id=None)
        message: QueuedMessage = await self._queue_in_task(
            chat_id,
            task_thread,
            text,
            files,
            mode,
            model,
            effort,
            speed,
            approvals,
            goal_mode,
            source,
            mode_audit=mode_audit,
            sent_claim=sent_claim,
        )
        started: RunHandle | None = self._active_on(task_thread)
        # A free task took the message at once and it left the queue: only its run can be moved, never its message.
        return RoutedMessage(
            kind="queued",
            thread_id=task_thread,
            run_id=None if started is None else started.run_id,
            message_id=message.id if await self._still_queued(message) else None,
        )

    async def _still_queued(self, message: QueuedMessage) -> bool:
        """Whether ``message``, delivered to its queue, waits there still. Taken for waiting when the queue cannot be
        read, as a failure here would say it was not delivered (item 3729): a page that then offers to move it is told
        it is gone."""
        try:
            queued: list[QueuedMessage] = await self._runtime.store.list_queued(message.thread_id)
        except (DotError, sqlite3.Error) as exc:
            log.warning("queue_not_read_after_delivery", thread_id=message.thread_id, error=str(exc))
            return True
        return any(waiting.id == message.id for waiting in queued)

    async def _start_routed(
        self,
        chat_id: str,
        thread_id: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        source: str,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> RoutedMessage:
        """A new task of the chat (item 2012); with ``chat_tasks`` at work, the message waits in the queue of the thread
        it was sent to until one ends."""
        run: RunRecord | None = await self._start_lane(
            chat_id,
            text,
            files,
            mode,
            model,
            effort,
            speed,
            approvals,
            goal_mode,
            source,
            mode_audit=mode_audit,
            sent_claim=sent_claim,
        )
        if run is not None:
            return RoutedMessage(kind="new", thread_id=run.thread_id, run_id=run.id, message_id=None)
        message: QueuedMessage = await self._queue_in_task(
            chat_id,
            thread_id,
            text,
            files,
            mode,
            model,
            effort,
            speed,
            approvals,
            goal_mode,
            source,
            mode_audit=mode_audit,
            sent_claim=sent_claim,
        )
        return RoutedMessage(kind="queued", thread_id=thread_id, run_id=None, message_id=message.id)

    async def _continue_task(
        self,
        chat_id: str,
        task: ChatTask,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        source: str,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> RoutedMessage:
        """The main model's word that ``text`` belongs to ``task`` (item 2012). One that ended asking the owner gets it
        as its next run, the words carried from its last run, so that they clear nothing and the run starts as tainted
        as that run ended. A task at work, one whose queue holds messages or is held, and one of a chat with
        ``chat_tasks`` at work take it in their queue instead."""
        store: Store = self._runtime.store
        busy: bool = (
            task.at_work
            or self._active_on(task.thread_id) is not None
            or bool(await store.list_queued(task.thread_id))
            or await store.queue_held(task.thread_id)
            or await store.chat_tasks_at_work(chat_id) >= self._runtime.config.agent.chat_tasks
        )
        if busy:
            message: QueuedMessage = await self._queue_carried(
                chat_id,
                task,
                text,
                files,
                mode,
                model,
                effort,
                speed,
                approvals,
                goal_mode,
                source,
                mode_audit=mode_audit,
                sent_claim=sent_claim,
            )
            return RoutedMessage(kind="queued", thread_id=task.thread_id, run_id=None, message_id=message.id)
        run, _ = await self._launch(
            text,
            mode,
            model,
            task.thread_id,
            source,
            None,
            effort,
            speed,
            approvals,
            goal_mode_asked(text, mode, goal_mode),
            RunOpening(
                text=text,
                files=files,
                resumed=None,
                once=None,
                carried=(task.newest_run_id,),
                picks=NO_PICKS,
                owner_words=message_words(text, source),
                mode_audit=mode_audit,
            ),
            None,
            sent_claim=sent_claim,
        )
        return RoutedMessage(kind="continued", thread_id=task.thread_id, run_id=run.id, message_id=None)

    async def _queue_in_task(
        self,
        chat_id: str,
        task_thread: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        source: str,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> QueuedMessage:
        """Put ``text`` in the queue of the task ``task_thread`` of the chat ``chat_id`` (item 2012): it starts as the
        task's next run, at once when the task is free, unless the chat has ``[agent] chat_tasks`` at work: then the
        queue is held for a free task (``tasks``), which a task's end releases (:meth:`_free_tasks`)."""
        await self._hold_if_full(chat_id, task_thread)
        return await self.queue(
            task_thread,
            text,
            files,
            mode,
            model,
            effort,
            speed,
            None,
            NO_PICKS,
            approvals,
            goal_mode,
            None,
            source,
            mode_audit=mode_audit,
            sent_claim=sent_claim,
        )

    async def _queue_carried(
        self,
        chat_id: str,
        task: ChatTask,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        source: str,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> QueuedMessage:
        """Put ``text``, which the main model said belongs to ``task``, in that task's queue as words carried from its
        newest run (item 2012): it starts the task's next run with them carried (:meth:`_start_queued`), so that a
        verdict of the model clears nothing, whenever it starts. Held for a free task as :meth:`_queue_in_task` is."""
        store: Store = self._runtime.store
        newest: RunRecord = await self._check_queued(
            task.thread_id, text, mode, model, speed, None, NO_PICKS, approvals, None, source
        )
        await self._hold_if_full(chat_id, task.thread_id)
        message: QueuedMessage = await store.add_queued_carried(
            task.thread_id,
            text,
            [file.id for file in files],
            mode,
            model,
            effort,
            speed,
            approvals,
            goal_mode,
            source,
            task.newest_run_id,
            mode_audit=mode_audit,
            sent_claim=sent_claim,
        )
        await self._queue_changed(task.thread_id, None, None, None)
        holder: RunHandle | None = self._active_on(task.thread_id)
        if holder is not None and holder.inbox.holding:
            # The owner has written: a run held by a ✋ goes on, as for any message queued (:meth:`queue`).
            with suppress(RunConflict):
                self.tell(holder.run_id, RELEASE_NOTE, "release")
        await self._drain(task.thread_id, newest.id)
        return message

    async def hold_for_free_task(self, thread_id: str) -> None:
        """Hold the queue of ``thread_id`` for a free task (item 2012) when a message put there would start a task of a
        chat that has ``[agent] chat_tasks`` at work: the way a message goes where it was sent, as before."""
        if not several_chat_tasks(self._runtime.config.agent.chat_tasks):
            return
        await self._hold_if_full(await self._chat_of(thread_id), thread_id)

    async def _hold_if_full(self, chat_id: str, task_thread: str) -> None:
        """Hold the queue of the task ``task_thread`` for a free task (``tasks``) when nothing works there and the chat
        ``chat_id`` has ``[agent] chat_tasks`` at work, so that what it is given waits for one of them to end. A run
        whose end is recorded but whose handle is not let go yet (:meth:`_close`) works there no longer: the store
        does not count it at work, another task may have taken its place, and what the task is given would start
        past the cap once the close finishes (item 3458)."""
        store: Store = self._runtime.store
        holder: RunHandle | None = self._active_on(task_thread)
        if task_at_work(None if holder is None else (await store.get_run(holder.run_id)).status):
            return
        if holds_for_free_task(await store.chat_tasks_at_work(chat_id), self._runtime.config.agent.chat_tasks):
            await store.hold_queue(task_thread, "tasks")

    async def _free_tasks(self, thread_id: str) -> None:
        """A task of a chat with several ended (item 2012): let the queues held for a free task go on, the chat's own
        first and then its lanes, oldest first, while the chat has fewer than ``[agent] chat_tasks`` at work."""
        store: Store = self._runtime.store
        chat_id: str = await self._chat_of(thread_id)
        cap: int = self._runtime.config.agent.chat_tasks
        for task_thread in free_task_order(chat_id, await store.lanes_of(chat_id)):
            # A thread whose last end is recorded but not followed yet keeps its wait: that end decides its queue
            # first, and may hold it for the owner instead of letting this end start it (item 3454).
            if end_waits_to_follow(task_thread, self._ends_to_follow):
                continue
            if not held_for_free_task(await store.queue_hold_reason(task_thread)):
                continue
            if holds_for_free_task(await store.chat_tasks_at_work(chat_id), cap):
                return
            # The reads above await: an end of this thread may have been recorded meanwhile and wait to be
            # followed, though none did when this freeing began. Its check is stale then, and letting go would
            # start what that end is about to hold for the owner (item 3458).
            if end_waits_to_follow(task_thread, self._ends_to_follow):
                continue
            # The count above is stale by the time the release runs: another task may have taken the free place
            # meanwhile, and a failed end whose following raised leaves no mark for the check above to see. The
            # store asks again where the hold is let go, in the same write (item 3520); a hold it keeps is not
            # drained here, and the next end to free a place lets it go.
            if not await store.release_tasks_hold(chat_id, task_thread, cap):
                continue
            # The release awaited too: an end of this thread may have been recorded while it waited and wait to
            # be followed now, though none did at the check above. That end decides the queue first, so the wait
            # this freeing let go is put back and nothing is drained here (item 3530).
            if end_waits_to_follow(task_thread, self._ends_to_follow):
                await store.hold_queue(task_thread, "tasks")
                continue
            await self._queue_changed(task_thread, None, None, None)
            newest: list[RunRecord] = await store.list_runs(1, task_thread)
            if newest:
                await self._drain(task_thread, newest[0].id)

    async def move_queued(self, message_id: str, to_thread: str | None) -> RoutedMessage:
        """Move a message the router put in a task's queue (item 2012, **Move**) to the task ``to_thread`` of the same
        chat, or to a new task (``None``): the owner's own word, as a quote is. One starting as its task's next run is
        refused, as an edit is."""
        store: Store = self._runtime.store
        message: QueuedMessage = await store.get_queued(message_id)
        if not moves_alone(message, (await store.get_thread(message.thread_id)).agent_id):
            raise InvalidValueError(
                "only a plain message moves to another task: an answer, a message for one level, for another agent "
                "than the chat's own, with picks or following a reaction stays where it is",
                {"message_id": message_id, "thread_id": message.thread_id},
            )
        chat_id: str = await self._chat_of(message.thread_id)
        if to_thread is not None and await self._chat_of(to_thread) != chat_id:
            raise InvalidValueError(
                "a message moves to a task of its own chat", {"message_id": message_id, "to_thread_id": to_thread}
            )
        await self._check_queued(
            chat_id if to_thread is None else to_thread,
            message.text,
            message.mode,
            message.model,
            message.speed,
            None,
            NO_PICKS,
            message.approvals,
            None,
            message.source,
        )
        files: tuple[StoredAttachment, ...] = await load_attachments(self._runtime.workspace, message.attachments)
        taken: QueuedMessage = await store.take_queued(message_id)
        # To its end whatever the request does: a move cut in the middle could not say whether it had delivered.
        return await uncancelled(self._move_or_put_back(chat_id, taken, files, to_thread))

    async def _move_or_put_back(
        self, chat_id: str, taken: QueuedMessage, files: tuple[StoredAttachment, ...], to_thread: str | None
    ) -> RoutedMessage:
        """Move ``taken``, and put it back where it was when the move raises: it raises only while the message has
        reached nobody (item 3729)."""
        try:
            moved: RoutedMessage = await self._move_taken(chat_id, taken, files, to_thread)
        except BaseException:
            await self._put_back(taken)
            raise
        await self._after_delivery(self._queue_changed(taken.thread_id, None, None, None), taken.thread_id, taken.id)
        log.info("message_moved", message_id=taken.id, from_thread=taken.thread_id, to_thread=to_thread)
        return moved

    async def _move_taken(
        self, chat_id: str, taken: QueuedMessage, files: tuple[StoredAttachment, ...], to_thread: str | None
    ) -> RoutedMessage:
        """Send a message taken out of its queue to the task ``to_thread`` (a new one for ``None``), as the owner's word
        (:meth:`move_queued`)."""
        if to_thread is None:
            return await self._start_routed(
                chat_id,
                taken.thread_id,
                taken.text,
                files,
                taken.mode,
                taken.model,
                taken.effort,
                taken.speed,
                taken.approvals,
                taken.goal_mode,
                taken.source,
                mode_audit=taken.mode_audit,
            )
        return await self._send_quoted(
            chat_id,
            to_thread,
            taken.text,
            files,
            taken.mode,
            taken.model,
            taken.effort,
            taken.speed,
            taken.approvals,
            taken.goal_mode,
            taken.source,
            mode_audit=taken.mode_audit,
        )

    async def move_run(self, run_id: str, to_thread: str | None) -> RoutedMessage:
        """Move a task's run at work (item 2012, **Move**: the router sent its words to the wrong task) to the task
        ``to_thread`` of the same chat or to a new task (``None``): the run is stopped and its goal goes there as the
        owner's own word, as a quote does. The files it was started with are not sent again. Refused, with a
        ``RunConflict``, for a run this process cannot stop and wait for (:meth:`_stoppable_here`), and when the run
        finished on its own before the stop reached it: its goal would then be done twice."""
        store: Store = self._runtime.store
        run: RunRecord = await store.get_run(run_id)
        if run.parent_run_id is not None or run.status not in WORKING_STATUSES:
            raise RunConflict("only a task's run at work can be moved", {"run_id": run_id, "status": run.status})
        chat_id: str = await self._chat_of(run.thread_id)
        if to_thread is not None and (await self._chat_of(to_thread) != chat_id or to_thread == run.thread_id):
            raise InvalidValueError(
                "a run moves to another task of its own chat", {"run_id": run_id, "to_thread_id": to_thread}
            )
        # Checked before the run is stopped, so that a move that could not start leaves the run as it was.
        await self._check_queued(
            chat_id if to_thread is None else to_thread,
            run.goal,
            run.mode,
            run.model,
            run.speed,
            None,
            NO_PICKS,
            run.approvals,
            None,
            run.source,
        )
        # The level the run ran at is no choice for a model that offers none (item 116): it then starts at its own.
        offered: bool = run.effort is not None and await self._level_offered(run.model, run.effort)
        effort: Effort | None = run.effort if offered else None
        stopped: RunHandle = await self._stoppable_here(run_id)
        await self._stop_run(run_id)
        # Its end is waited for, so that its place in the chat is free for the task its words start.
        await stopped.finished.wait()
        if (await store.get_run(run_id)).status == "done":
            raise RunConflict("the run finished before it could be stopped: it was not moved", {"run_id": run_id})
        log.info("run_moved", run_id=run_id, from_thread=run.thread_id, to_thread=to_thread)
        if to_thread is None:
            return await self._start_routed(
                chat_id,
                run.thread_id,
                run.goal,
                (),
                run.mode,
                run.model,
                effort,
                run.speed,
                run.approvals,
                run.goal_mode,
                run.source,
            )
        return await self._send_quoted(
            chat_id,
            to_thread,
            run.goal,
            (),
            run.mode,
            run.model,
            effort,
            run.speed,
            run.approvals,
            run.goal_mode,
            run.source,
        )

    async def _stoppable_here(self, run_id: str) -> RunHandle:
        """The handle of the run ``run_id`` that this process drives and no stop has reached yet, waited for while it
        is being launched. No await follows the check, so a caller that stops the run next is the only one to have
        found it so. Raises ``RunConflict`` for any other: a run another process drives goes on until that process
        answers a stop, so nothing may take its place before then."""
        launching: _Launching | None = self._launching.get(run_id)
        if launching is not None:
            await launching.over.wait()
        handle: RunHandle | None = self._handles.get(run_id)
        if handle is None or handle.cancel.is_set():
            raise RunConflict(
                "only a run at work in this process is moved: this one ended, is being stopped, or a dotx command "
                "drives it (stop it and send your message again)",
                {"run_id": run_id},
            )
        return handle

    async def _chat_of(self, thread_id: str) -> str:
        """The chat of the thread ``thread_id``: itself, or the chat it is a lane of."""
        thread: ThreadRecord = await self._runtime.store.get_thread(thread_id)
        return thread_id if thread.lane_of is None else thread.lane_of

    async def edit_queued(self, message_id: str, text: str) -> str:
        """Change the text of a queued message; returns its chat. One starting as the chat's next run, and the answer to
        a card, are refused."""
        store: Store = self._runtime.store
        await store.edit_queued(message_id, text)
        thread_id: str = (await store.get_queued(message_id)).thread_id
        await self._queue_changed(thread_id, None, None, None)
        return thread_id

    async def edit_queued_with_files(self, message_id: str, text: str, files: Sequence[StoredAttachment]) -> str:
        """Change the text of a queued message and the files it carries (item 376); returns its chat. One starting as
        the chat's next run, and the answer to a card, are refused."""
        store: Store = self._runtime.store
        await store.edit_queued_with_files(message_id, text, [file.id for file in files])
        thread_id: str = (await store.get_queued(message_id)).thread_id
        await self._queue_changed(thread_id, None, None, None)
        return thread_id

    async def remove_queued(self, message_id: str) -> str:
        """Take a message out of its chat's queue; returns its chat. One starting as the chat's next run is refused, and
        so is the answer to a card: its card reads answered, so that deleting it would lose the answer (item 3070)."""
        store: Store = self._runtime.store
        thread_id: str = (await store.get_queued(message_id)).thread_id
        await store.delete_queued(message_id)
        await self._queue_changed(thread_id, None, None, None)
        return thread_id

    async def order_queue(self, thread_id: str, message_ids: Sequence[str]) -> None:
        await self._runtime.store.order_queue(thread_id, message_ids)
        await self._queue_changed(thread_id, None, None, None)

    async def steer_queued(self, message_id: str) -> str:
        """Send a queued message, with its files, to the run at work on its chat now (:meth:`steer`) and take it out of
        the queue; returns its chat. A chat where no run of this process works has none to steer, and a message starting
        as the chat's next run is refused, as is one queued with picks (item 318), which a run at work cannot take: it
        stays in the queue to start a run of its own. The message leaves the queue as it is before it is sent, so that
        nothing starts, changes or removes it meanwhile, goes back when the run ended in that moment, and stays in the
        store until the run reads it (:meth:`_take_to_steer`). The follow-up of a reaction (item 586) goes with what
        it follows up, as a note that vouches for nothing (:meth:`tell`). The answer to a question or to a step kept
        for the owner goes only to a run that takes the answers of its task (:meth:`_takes_answers_of`, items 2280
        and 2298), as such an answer."""
        store: Store = self._runtime.store
        message: QueuedMessage = await store.get_queued(message_id)
        if message.picks != NO_PICKS:
            raise InvalidValueError(
                "a message queued with plugins, skills or Plan first starts a run of its own, since the run at work "
                "cannot take them: it stays in the queue",
                {"message_id": message_id, "thread_id": message.thread_id},
            )
        question: ApprovalRecord | None = None if message.answers is None else await store.get_approval(message.answers)
        asked: RunRecord | None = None if question is None else await self._asker_of(question)
        working: RunHandle | None = self._active_on(message.thread_id)
        if asked is not None and (working is None or not await self._takes_answers_of(working, asked)):
            raise InvalidValueError(
                "the answer to a question or a kept step goes on with the task that asked, not with the run at "
                "work: it stays in the queue",
                {"message_id": message_id, "thread_id": message.thread_id, "approval_id": message.answers},
            )
        if working is None:
            raise RunConflict("no run works on the chat to steer", {"thread_id": message.thread_id})
        files: tuple[StoredAttachment, ...] = await load_attachments(self._runtime.workspace, message.attachments)
        key, taken = await self._take_to_steer(message, asked)
        handle: RunHandle | None = self._active_on(taken.thread_id)
        try:
            if handle is None:
                raise RunConflict("no run works on the chat to steer", {"thread_id": taken.thread_id})
            if question is not None and asked is not None:
                # The answer to a question of the task the run at work goes on with (item 2280), as its answer: checked
                # again on the run it reaches, since the one checked above may have ended meanwhile and another task
                # taken the chat.
                if not await self._takes_answers_of(handle, asked):
                    raise InvalidValueError(
                        "the answer to a question or a kept step goes on with the task that asked, not with the "
                        "run at work: it stays in the queue",
                        {"message_id": message_id, "thread_id": taken.thread_id, "approval_id": question.id},
                    )
                try:
                    await self._hand_answer(handle, question, asked, taken, files)
                except asyncio.QueueShutDown as exc:
                    raise RunConflict("the run is not active", {"run_id": handle.run_id}) from exc
            elif taken.follow_up is None:
                # A spoken request asks as one wherever it goes (item 2652): the run it steers waits for the owner's
                # tap before its outward steps, marked before it can read the words.
                if taken.source == VOICE_SOURCE:
                    await self._steered_by_voice(handle)
                self.steer(handle.run_id, taken.text, files, source=taken.source, sent_as=taken.id, pending_steer=key)
            else:
                # The words of a reaction, sent on from the queue, are the owner's to send and the page draws them as
                # their message (their press, of what they may have edited, leaves its line); but the reaction vouches
                # for nothing, so the note the run reads around them does not either.
                self.tell(
                    handle.run_id,
                    queued_reaction_note(taken.text, taken.follow_up.context),
                    None,
                    taken.text,
                    files,
                    source=taken.source,
                    follow_up=taken.follow_up,
                    pending_steer=key,
                )
        except BaseException:
            await uncancelled(self._put_back(taken) if key is None else self._return_steer(key, taken.thread_id))
            raise
        # Delivered into the run at work: the typed words answer the chat's open cards now (item 2697), before the
        # pages are told the queue moved, as the run's end closes them before its own queue event.
        await self._delivered_from_queue(taken)
        await self._queue_changed(taken.thread_id, None, None, None)
        return taken.thread_id

    async def _take_to_steer(self, message: QueuedMessage, asked: RunRecord | None) -> tuple[str | None, QueuedMessage]:
        """Take ``message`` out of its queue for :meth:`steer_queued`. With the key it returns, the message stays in the
        store until the run reads it, so that a daemon that dies meanwhile loses nothing (item 4326). The answer to a
        card of the run ``asked`` goes its own way, and the thread of a delegated run keeps nothing for a queue: those
        have no key."""
        store: Store = self._runtime.store
        holder: RunHandle | None = self._active_on(message.thread_id)
        if asked is None and holder is not None and holder.parent_run_id is None:
            return await store.admit_queued_steer(message.id, holder.run_id)
        return None, await store.take_queued(message.id)

    async def send_queued_now(self, message_id: str) -> str:
        """Start a queued message as its chat's next run now, without waiting for the run at work (item 2106, the
        queue's **Send now**); returns its chat. The message goes first in the queue, and the run of this process at
        work on the chat is stopped (:meth:`stop`): that stop starts the message (:meth:`_follow_queue`) instead of
        holding the queue as a stop does, and the rest of the queue follows it as before. With no run at work the
        message starts at once, an owner's or a crash's hold let go for it; a hold for a free task of a chat with
        several (item 2012) stays, and the message starts first when one is free. The message starts once, through
        the queue's claim (:meth:`_drain`), whether the stop or the run's own end gets there first. A run at work that
        another process drives (a ``dotx`` command), or one still starting, is refused: its end moves the queue in the
        process that drives it."""
        store: Store = self._runtime.store
        message: QueuedMessage = await store.get_queued(message_id)
        thread_id: str = message.thread_id
        newest: list[RunRecord] = await store.list_runs(1, thread_id)
        # Refused before anything changes: the queue stays as it was.
        if newest and newest[0].status in WORKING_STATUSES and self._active_on(thread_id) is None:
            raise RunConflict(
                "the run at work on the chat is not one this process can stop (a dotx command drives it, or it is "
                "starting): send the message now again once it has started or ended",
                {"thread_id": thread_id, "run_id": newest[0].id, "message_id": message_id},
            )
        ids: list[str] = [queued.id for queued in await store.list_queued(thread_id)]
        if message_id not in ids:
            # The queue was emptied between the read of the message and this one: the message started or was removed.
            raise RunConflict(
                "the message is no longer queued: it started or was removed",
                {"thread_id": thread_id, "message_id": message_id},
            )
        if ids[0] != message_id:
            await store.order_queue(thread_id, [message_id, *(other for other in ids if other != message_id)])
        # The press is the owner's word that the queue goes on.
        if await store.queue_hold_reason(thread_id) in ("owner", "crash"):
            await store.release_queue(thread_id)
        handle: RunHandle | None = self._active_on(thread_id)
        if handle is not None:
            self._sent_now.add(handle.run_id)
            try:
                await self._stop_run(handle.run_id)
            except RunConflict:
                # It ended in that moment. An end still to be followed finds the mark and starts the message; one
                # followed already may have held the queue again, which the press lets go here.
                if await store.queue_hold_reason(thread_id) in ("owner", "crash"):
                    await store.release_queue(thread_id)
            else:
                await self._queue_changed(thread_id, None, None, None)
                log.info("queued_message_sent_now", thread_id=thread_id, message_id=message_id, stopped=handle.run_id)
                return thread_id
        await self._queue_changed(thread_id, None, None, None)
        # A chat whose runs are gone (pruned with age) has none to follow: the message starts all the same.
        await self._drain(thread_id, newest[0].id if newest else None, following=newest[0].id if newest else None)
        log.info("queued_message_sent_now", thread_id=thread_id, message_id=message_id, stopped=None)
        return thread_id

    async def _put_back(self, message: QueuedMessage) -> None:
        """Put a message taken to steer the run at work back where it was, now that the run ended in that moment, and
        move the queue on as the end of that run does (:meth:`_follow_queue`), since that end may have found the queue
        without it; a run whose end is not stored yet moves the queue on itself, and finds it there."""
        await self._runtime.store.put_back_queued(message)
        await self._follow_ended(message.thread_id)

    async def _return_steer(self, key: str, thread_id: str) -> None:
        """:meth:`_put_back` for a message kept for the run that did not take it."""
        await self._runtime.store.return_queued_steer(key)
        await self._follow_ended(thread_id)

    async def _follow_ended(self, thread_id: str) -> None:
        """Move the queue of ``thread_id`` on as the end of its newest run does, for a message put in it as that run
        ended. A run ``ending`` has not ended: its own end moves the queue on."""
        newest: list[RunRecord] = await self._runtime.store.list_runs(1, thread_id)
        if newest and newest[0].status not in OCCUPIED_STATUSES:
            await self._follow_queue(newest[0], newest[0].status)

    async def resume_queue(self, thread_id: str) -> None:
        """Let a held queue go on: its next message starts now when no run works on the chat, else after that run."""
        await self._runtime.store.release_queue(thread_id)
        await self._queue_changed(thread_id, None, None, None)
        # A chat whose runs are gone (pruned with age) starts its queue all the same, with no run to follow. The
        # press is the owner's word, so it follows the newest end itself rather than wait for its tail.
        newest_id: str | None = await self._newest_run_id(thread_id)
        await self._drain(thread_id, newest_id, following=newest_id)

    @_enters
    async def decide(
        self,
        approval_id: str,
        approve: bool,
        source: str,
        note: str,
        proof: PaymentProof | None,
        allow_payment: bool = False,
    ) -> ApprovalRecord:
        """Record the user's decision on an approval or a question (``ApprovalBroker.resolve``); ``source`` is where it
        was made (``ui``, ``cli``).

        The answer to a question a run left carries the work on: it goes to the question's thread as the user's
        message, into the run active there, or else, after the goal of the run that asked, as the goal of a new run on
        the thread, of ``source`` and with the mode, model, effort, approvals and goal mode of the run that asked; so
        that run's goal check, the task its continuity note pins and its title keep the task. A run of another process
        (``dotx run``) working on the thread cannot be steered from here, so the answer is refused until it has ended.
        The answer to a card left for the owner is stored first, and only the call that stored it delivers it, so that
        no failure after a delivery delivers it again (item 3730, :meth:`_carry_stored`); an empty answer is refused.
        Skipping such a question only denies it. A secret saved on a card a run left (item 4040, ``approve`` with no
        note: the value is held for the chat already) carries the work on too, in Dot's words (:meth:`_carry_secret`),
        and so does a short code sent in words from such a card, as an answer.
        """
        async with self._answering:
            record: ApprovalRecord = await self._runtime.store.get_approval(approval_id)
            if record.status != "left":
                return await self._runtime.approvals.resolve(approval_id, approve, source, note, proof, allow_payment)
            if allow_payment:
                raise RunConflict(
                    "a step kept for you is done by you: allow a payment on its card while it waits",
                    {"approval_id": approval_id},
                )
            # A request cancelled between the store and the delivery must not leave the answer with nobody.
            entered: StopMarks = self._entered_marks()
            return await uncancelled(self._decide_left(entered, record, approve, source, note, proof, ()))

    @_enters
    async def answer_with_files(
        self, approval_id: str, source: str, note: str, files: tuple[StoredAttachment, ...]
    ) -> ApprovalRecord:
        """Answer a question with ``note`` and the ``files`` that go with it (item 4423). To a question a run left they
        go wherever its answer goes (:meth:`decide`); a run that waits on its question gets the answer from its call and
        reads the files before its next step, and one that ends before it does keeps them in its thread. A run of
        another process cannot be handed them, so it is refused."""
        async with self._answering:
            record: ApprovalRecord = await self._runtime.store.get_approval(approval_id)
            if record.tool != ASK_USER_TOOL or record.kept_until is not None:
                raise InvalidValueError("files go with the answer to a question alone", {"approval_id": approval_id})
            if note.strip() == "":
                raise InvalidValueError("the answer to the question is empty", {"approval_id": approval_id})
            if record.status == "left":
                entered: StopMarks = self._entered_marks()
                return await uncancelled(self._decide_left(entered, record, True, source, note, None, files))
            waiting: RunHandle | None = self._handles.get(record.run_id)
            if waiting is None:
                raise RunConflict(
                    "the run that asked works in another process, which takes no files with an answer",
                    {"approval_id": approval_id, "run_id": record.run_id},
                )
            answered: ApprovalRecord = await self._runtime.approvals.resolve(approval_id, True, source, note, None)
            sent: UserInput = _answer_files_input(answered, files, source)
            try:
                waiting.inbox.put_nowait(sent)
            except asyncio.QueueShutDown:
                # Stopped as the answer came: the chat's next run reads them, as it does what an ended run left unread.
                run: RunRecord = await self._runtime.store.get_run(record.run_id)
                await uncancelled(self._keep_in_thread(run, sent, await self._ended_tainted(run.id)))
            return answered

    async def _decide_left(
        self,
        entered: StopMarks,
        record: ApprovalRecord,
        approve: bool,
        source: str,
        note: str,
        proof: PaymentProof | None,
        files: tuple[StoredAttachment, ...],
    ) -> ApprovalRecord:
        """The answer to the ``left`` card ``record``, as :meth:`decide` says, with its ``files``. It runs in a task of
        its own, so it is given ``entered``, the stops as :meth:`decide` read them (item 3722)."""
        with self._entering(entered):
            if record.kept_until is not None:
                return await self._decide_kept(record, approve, source, note, proof)
            carry: Callable[[], Awaitable[str | None]]
            if approve and record.severity == SECRET_SEVERITY:
                carry = partial(self._carry_secret, record, source)
            elif record.severity == SECRET_SEVERITY and source == UI_SOURCE and note.strip():
                # A code too short to hold, sent in words from the card (item 1073): the owner's answer to the run.
                carry = partial(self._carry_on, record, source, note.strip(), files)
            elif approve:
                if note.strip() == "":
                    raise InvalidValueError("the answer to the question is empty", {"approval_id": record.id})
                carry = partial(self._carry_on, record, source, note, files)
            elif record.args.get(MID_RUN_KEY) is True:
                carry = partial(self._tell_dismissed, record)
            else:
                return await self._runtime.approvals.resolve(record.id, False, source, note, proof)
            answered: ApprovalRecord = await self._runtime.approvals.take_answer(record, approve, source, note, proof)
            return await self._carry_stored(answered, carry, Exception)

    async def _carry_stored(
        self, stored: ApprovalRecord, carry: Callable[[], Awaitable[str | None]], undelivered: type[Exception]
    ) -> ApprovalRecord:
        """Deliver with ``carry`` the answer stored on the card ``stored``, then tell the pages. ``carry`` returns the
        chat in whose queue the answer waits, if it waits there, and raises only with the answer delivered to nobody:
        an ``undelivered`` error opens the card again for another answer. Any other leaves it decided."""
        try:
            queued_in: str | None = await carry()
        except undelivered:
            await self._runtime.approvals.reopen(stored)
            raise
        await self._runtime.approvals.announce(stored)
        if queued_in is not None:
            # After the delivery: a failure here must not open the card again, which would queue the answer twice.
            await self._queue_changed(queued_in, None, None, None)
        return stored

    async def _delivered_from_queue(self, message: QueuedMessage) -> None:
        """A typed message delivered from a chat's queue answers that chat's open cards, as one sent into the run at
        work does (item 2683): at its delivery, not when it was queued, so that a message deleted or moved before it
        reached a run leaves its card open (item 2697). The answer a press on a card made (``answers``) and a
        reaction's follow-up are no message the owner typed, and answer no other card."""
        if answers_on_delivery(message):
            await close_answered_cards(self, message.thread_id, message.text, message.created_at, message.source)

    async def answered_in_chat(self, thread_id: str, text: str, sent_at: float) -> None:
        """Close as answered the choice cards of the chat ``thread_id`` that the owner answered by writing ``text`` in
        it instead of pressing them (item 2683): the questions its runs asked while they worked (``mid_run``), which
        say "Or answer in the chat below", whether the run went on without them or waits on one (``pending``, item
        3048: resolving it wakes the run with the typed words, instead of the approval timeout). Only the cards
        asked by ``sent_at``, when the message came in: one its run asked after reading it is a new question. The
        message itself goes where it was sent; the card keeps it as its note. A question a ``finish`` left has an
        answer of its own in the panel. It takes the lock a press on a card takes, which hands the answer over
        before storing it, so that one card is never answered both ways; a card decided meanwhile keeps its
        decision. A sending calls it through :func:`dotagent.agent.question_cards.close_answered_cards`, after the
        send: a failure here is logged there and never fails the send (item 2697)."""
        if not text.strip():
            return
        async with self._answering:
            for card in await self._runtime.store.chat_questions(thread_id):
                if not (answerable_in_chat(card) and asked_before(card, sent_at)):
                    continue
                try:
                    if card.status == "pending":
                        await self._runtime.approvals.resolve(
                            card.id, True, CHAT_DECIDER, answered_in_chat(text).note, None
                        )
                    else:
                        await self._runtime.approvals.end_card(card, answered_in_chat(text))
                except RunConflict:
                    continue

    async def resumable(self, run: RunRecord) -> bool:
        """Whether ``run`` can be resumed: see :func:`dotagent.agent.resume.can_resume`."""
        return can_resume(run, await self._newest_run_id(run.thread_id))

    @_enters
    async def resume(self, run_id: str) -> RunRecord:
        """Resume by hand a run that was cut off, is blocked, failed, or that the owner stopped (item 2278;
        :func:`dotagent.agent.resume.handoff_of`): a new run on its thread goes on from where it stopped. Refused
        unless :meth:`resumable` allows it; any source may be resumed this way."""
        old: RunRecord = await self._to_resume_by_hand(run_id)
        async with self._taken_plan_resume(old):
            return await self._resume(old, await interrupted_calls_now(self._runtime, old), False)

    @_enters
    async def resume_on(self, run_id: str, model: str) -> RunRecord:
        """:meth:`resume` on the ``model`` the owner picked (item 4048), with the reasoning level and the speed of the
        run that stopped as near as that model offers them. Only that run goes on there: the chat's own model stays."""
        old: RunRecord = await self._to_resume_by_hand(run_id)
        ref: ModelRef = parse_model_ref(model)
        await self.check_model_answers(ref)
        chosen: ResumeChoices = await self._choices_on(old, ref)
        log.info("run_resumed_on_a_picked_model", run_id=old.id, model=model, was=old.model)
        async with self._taken_plan_resume(old):
            # Marked on the run that stopped, before the moved run starts (item 4066): a crash between the two, or a
            # plain resume after the moved run, still never arms an auto-resume for this task.
            await self._runtime.bus.emit(
                old.id, plan_limit_resumes.MOVED_TO_MODEL_EVENT, {"model": model, "from_run_id": old.id}, True
            )
            try:
                return await self._go_on(old, await interrupted_calls_now(self._runtime, old), False, chosen)
            except DotError:
                # Refused, so nothing moved: the mark is taken back.
                await self._runtime.bus.emit(
                    old.id, plan_limit_resumes.MOVED_TO_MODEL_EVENT, {"model": None, "from_run_id": old.id}, True
                )
                raise

    async def _choices_on(self, old: RunRecord, ref: ModelRef) -> ResumeChoices:
        """What ``old`` goes on with on the model ``ref``: its level and speed as near as that model offers them."""
        info: ModelInfo = await self._runtime.router.model_info(ref)
        return ResumeChoices(
            model=ref.label,
            effort=None if old.effort is None else effective_effort(info.efforts, old.effort),
            speed=old.speed if offers_fast_mode(ref) else "standard",
        )

    async def _to_resume_by_hand(self, run_id: str) -> RunRecord:
        """The run ``run_id``, when it can go on by hand; refused with why otherwise."""
        old: RunRecord = await self._runtime.store.get_run(run_id)
        newest_run_id: str | None = await self._newest_run_id(old.thread_id)
        if not can_resume(old, newest_run_id):
            raise RunConflict(
                "only the newest run of a thread that was cut off, blocked, failed or stopped after a step, and that "
                "no other run started, can be resumed",
                {
                    "run_id": old.id,
                    "status": old.status,
                    "result": truncate_tail(old.result, _REFUSED_RESULT_CHARS),
                    "parent_run_id": old.parent_run_id,
                    "newest_run_id": newest_run_id,
                },
            )
        return old

    async def resume_safe(self) -> tuple[RunRecord, ...]:
        """Resume the runs that :func:`dotagent.agent.resume.resumes_on_start` allows among those that ended at most
        ``[agent] resume_within_s`` seconds ago; for the daemon, when it starts. A run that cannot be resumed is logged
        and left for the owner, and a cut-off run a row of whose record or history does not decode is marked failed
        with the reason (item 3682): neither keeps the daemon from starting. A store that cannot list those runs,
        cannot mark one failed, or fails a read for any other reason stops the start."""
        since: float = time.time() - self._runtime.config.agent.resume_within_s
        try:
            run_ids: list[str] = await self._runtime.store.run_ids_finished_since(since)
        except sqlite3.DatabaseError as error:
            raise StoreError(
                "the store cannot list the runs to resume, so Dot cannot start: restore the database from a backup",
                {"since": since, "error": str(error)},
            ) from error
        resumed: list[RunRecord] = []
        for run_id in run_ids:
            try:
                run: RunRecord | None = await self._resume_on_start(run_id)
            except UnreadableRowError as error:
                await self._fail_unreadable(run_id, error)
                continue
            except DotError as exc:
                log.warning("resume_on_start_failed", run_id=run_id, error=exc.message, context=exc.context)
                continue
            if run is not None:
                resumed.append(run)
        return tuple(resumed)

    async def _resume_on_start(self, run_id: str) -> RunRecord | None:
        """The run that goes on from the run ``run_id`` at the daemon's start, ``None`` when that run was not cut off
        or :func:`dotagent.agent.resume.resumes_on_start` leaves it for the owner. ``UnreadableRowError`` comes only
        from the reads before anything starts."""
        cut: _CutRun | None = await self._read_cut_run(run_id)
        if cut is None or cut.run.id != cut.newest_run_id or cut.restart_held:
            return None
        if any(held_back(call) for call in cut.calls):
            # Whoever started it, the run may have sent something: a report that comes later leaves its chat alone too.
            # A helper's run is judged with the run that waits on it.
            if cut.run.parent_run_id is None and cut_by_restart(cut.run):
                await self._runtime.store.keep_restart_resume_held(cut.run.id)
            return None
        if not resumes_on_start(cut.run, cut.newest_run_id, cut.calls):
            return None
        if await held_by_owner(self._runtime.store, cut.run.id):
            return None  # The owner's ✋ stands (item 4288): what they do takes it up, not a start of Dot's.
        return await self._resume(cut.run, cut.calls, True)

    async def _read_cut_run(self, run_id: str) -> _CutRun | None:
        """The run ``run_id`` with what a resume reads of its history, ``None`` when it was not cut off. A row of its
        record or history that does not decode is an ``UnreadableRowError``; any other failure of the store goes on
        as it is."""
        with _decoding(run_id):
            old: RunRecord = await self._runtime.store.get_run(run_id)
            if cut_off_by(old) is None:
                return None
            calls, held = await read_interrupted_calls(self._runtime, old)
            return _CutRun(old, calls, await self._newest_run_id(old.thread_id), held)

    async def _newest_readable_run(self, thread_id: str) -> RunRecord | None:
        """The newest run of the chat ``thread_id`` for its queue at the daemon's start: ``None`` when there is none, or
        when its row does not decode (item 3793), so that the queue waits for the owner and the daemon starts."""
        try:
            newest: list[RunRecord] = await self._runtime.store.list_runs(1, thread_id)
        except (sqlite3.OperationalError, UnreadableRowError) as error:
            reason: str | None = unreadable_reason(error)
            if reason is None:
                raise
            log.warning("queue_newest_run_unreadable", thread_id=thread_id, error=reason)
            return None
        return newest[0] if newest else None

    async def _fail_unreadable(self, run_id: str, error: UnreadableRowError) -> None:
        """Mark failed, with the reason the pages show, the run ``run_id`` that a stop cut off and whose record or
        history could not be read at the daemon's start (item 3682); any other run keeps its end, and is logged at
        info, as one marked at an earlier start is. A write the store refuses is a ``StoreError`` that stops the
        start."""
        reason: str = str(error.context["error"])
        marked: bool = await self._runtime.store.fail_unreadable_run(
            run_id,
            f"{PREFIX_INTERNAL_ERROR}Dot could not read this run when it started, so it did not resume it: {reason}",
            CUT_OFF_ENDINGS,
        )
        if marked:
            log.warning("resume_on_start_unreadable", run_id=run_id, error=reason, raised=error.context["raised"])
        else:
            log.info("resume_on_start_unreadable_kept", run_id=run_id, error=reason)

    async def auto_resume_at(self, run_id: str) -> float | None:
        """When ``run_id`` goes on by itself after the plan's reset (item 4066), ``None`` when it does not."""
        entry = None if self._resume_mode == "off" else await plan_limit_resumes.entry_of(self._runtime.store, run_id)
        return None if entry is None or entry.claimed_at is not None or entry.dropped else entry.due_at

    async def cancel_auto_resume(self, run_id: str) -> None:
        """The owner cancelled ``run_id`` going on by itself (item 4066): drop it. The helpers' reports that waited
        for it wake the chat as item 1669 says."""
        run: RunRecord = await self._runtime.store.get_run(run_id)
        await self._drop_plan_resumes((run_id,), (), False)
        await self._tell_helper_reports(run.thread_id)

    async def _drop_plan_resumes(self, run_ids: Collection[str], thread_ids: Collection[str], everything: bool) -> None:
        """Forget the auto-resumes of ``run_ids``, ``thread_ids``, or ``everything`` (4066), counted first."""
        for key in (*run_ids, *thread_ids, *(("*",) if everything else ())):
            self._plan_drops[key] = self._plan_drops.get(key, 0) + 1
        store: Store = self._runtime.store
        async with self._plan_resume_lock:
            chats: frozenset[str] = await plan_limit_resumes.drop(store, run_ids, thread_ids, everything)
        for thread_id in chats:
            await store.bump_thread_revision(thread_id)  # its card says when the task goes on

    @asynccontextmanager
    async def _taken_plan_resume(self, old: RunRecord) -> AsyncIterator[None]:
        """Take ``old``'s auto-resume out while a resume by hand starts (4066), refused while another process claimed
        it. A start that is refused (its model cannot answer yet) leaves the run as it was, waiting for the reset
        (item 4155), unless the owner took the task back meanwhile."""
        before: tuple[int, ...] = self._plan_drops_of(old.id, old.thread_id)
        async with self._plan_resume_lock:
            taken: plan_limit_resumes.Taken = await plan_limit_resumes.take(self._runtime.store, old.id, time.time())
        if taken.claimed:
            raise RunConflict("the run is already going on by itself after the plan's reset", {"run_id": old.id})
        await self._runtime.store.bump_thread_revision(old.thread_id)
        await self._to_resume_by_hand(old.id)
        try:
            yield
        except DotError:
            if taken.entry is not None:
                await self._keep_plan_resume(taken.entry, before)
            raise

    def _plan_drops_of(self, run_id: str, thread_id: str) -> tuple[int, ...]:
        """How often the auto-resume of the run or the chat, or every one, was dropped so far (4066)."""
        return tuple(self._plan_drops.get(key, 0) for key in (run_id, thread_id, "*"))

    async def _keep_plan_resume(self, entry: plan_limit_resumes.PlanLimitResume, before: tuple[int, ...]) -> bool:
        """Store ``entry``, unless its task was taken back since :meth:`_plan_drops_of` said ``before``; whether it was
        stored. The stops are looked at last: nothing is waited for between that look and the write."""
        async with self._plan_resume_lock:
            if (
                self._plan_drops_of(entry.run_id, entry.thread_id) != before
                or self.resume_mode() == "off"
                or await asyncio.to_thread(failsafe_path().exists)
                or await self.stopped_since_entry(entry.thread_id)
            ):
                log.info("plan_limit_resume_not_armed", run_id=entry.run_id, why="the owner took the task back")
                return False
            self._plan_armed[entry.run_id] = self._stop_marks()
            await plan_limit_resumes.put(self._runtime.store, entry)
        await self._runtime.store.bump_thread_revision(entry.thread_id)  # its card says when the task goes on
        return True

    async def _arm_plan_limit_resume(self, run: RunRecord) -> None:
        """Keep ``run``, which the plan's limit just ended, to go on by itself a minute after the reset (4066),
        when the owner started its task in the app. One that already went on by itself arms again only after a
        tool step and fewer than :data:`MOST_IN_A_ROW` in a row; a moved task (4048), no reset named, and
        ``resume = "off"`` arm nothing. A Stop, cancel or starting message meanwhile is not lost."""
        if self._resume_mode == "off":
            return
        before: tuple[int, ...] = self._plan_drops_of(run.id, run.thread_id)
        self._plan_arming.add(run.thread_id)
        try:
            if await self.stopped_since_entry(run.thread_id):
                return
            store: Store = self._runtime.store
            limited, resets_at = plan_limit_of(await store.last_event(run.id, "run_finished"))
            if not limited or resets_at is None or run.parent_run_id is not None:
                return
            if await held_by_owner(store, run.id):
                return  # Held by the owner's hold (item 4288): no going on by itself is promised.
            if await self._moved_to_model(run):
                return
            count: int | None = await self._plan_resume_count(run)
            if count is None:
                return
            entry: plan_limit_resumes.PlanLimitResume = plan_limit_resumes.PlanLimitResume(
                run_id=run.id, thread_id=run.thread_id, due_at=resets_at + plan_limit_resumes.AFTER_RESET_S, count=count
            )
            if not await self._keep_plan_resume(entry, before):
                return
        finally:
            self._plan_arming.discard(run.thread_id)
        log.info("plan_limit_resume_armed", run_id=run.id, thread_id=run.thread_id, due_at=entry.due_at, count=count)

    async def _moved_to_model(self, run: RunRecord) -> bool:
        store: Store = self._runtime.store
        seen: set[str] = set()
        current: str | None = run.id
        while current is not None and current not in seen:
            seen.add(current)
            moved: EventRecord | None = await store.last_event(current, plan_limit_resumes.MOVED_TO_MODEL_EVENT)
            if moved is not None and moved.data.get("model") is not None:
                return True
            resumed: EventRecord | None = await store.last_event(current, RESUMED_EVENT)
            before: JsonValue = None if resumed is None else resumed.data.get("from_run_id")
            current = before if isinstance(before, str) else None
        return False

    async def _plan_resume_count(self, run: RunRecord) -> int | None:
        if run.source in APP_MESSAGE_SOURCES:
            return 0
        if run.source != RESUME_SOURCE or await origin_source(self._runtime, run) not in APP_MESSAGE_SOURCES:
            return None
        store: Store = self._runtime.store
        auto: EventRecord | None = await store.last_event(run.id, plan_limit_resumes.AUTO_RESUMED_EVENT)
        if auto is None:
            resumed: EventRecord | None = await store.last_event(run.id, RESUMED_EVENT)
            if resumed is None or resumed.data.get("automatic") is not True:
                return 0
            from_run_id: JsonValue = resumed.data.get("from_run_id")
            auto = (
                await store.last_event(from_run_id, plan_limit_resumes.AUTO_RESUMED_EVENT)
                if isinstance(from_run_id, str)
                else None
            )
            if auto is None:
                return 0
        count: JsonValue = auto.data.get("count")
        if not isinstance(count, int) or isinstance(count, bool) or count >= plan_limit_resumes.MOST_IN_A_ROW:
            return None
        return count if await store.result_steps(run.id) else None

    @_enters
    async def resume_due(self, now: float) -> int:
        """Go on with every run whose plan reset has passed by ``now`` (wall clock), for the daemon's tick
        (item 4066): the store's row is read at each tick, each entry claimed before its run starts."""
        if self._stopping:
            return 0
        marks: StopMarks = self._entered_marks()
        started: int = 0
        tried: set[str] = set()  # entries a restart refused: not claimed again this tick, or it would spin
        while True:
            entries = await plan_limit_resumes.stored(self._runtime.store)
            if not entries or min(entry.due_at for entry in entries.values()) > now:
                return started
            async with self._plan_resume_lock:
                entry: plan_limit_resumes.PlanLimitResume | None = await plan_limit_resumes.claim_next(
                    self._runtime.store, now, tried
                )
            if entry is None:
                return started
            tried.add(entry.run_id)
            started += await self._fire_plan_resume(entry, self._plan_armed.get(entry.run_id, marks), now)

    async def _plan_resume_taken_back(
        self, entry: plan_limit_resumes.PlanLimitResume, old: RunRecord, marks: StopMarks
    ) -> str | None:
        """Why the owner has taken ``entry``'s task back since it was claimed (item 4066), ``None`` when not."""
        if self._resume_mode == "off":
            return "[agent] resume is off"
        if await asyncio.to_thread(failsafe_path().exists):
            return "the emergency stop is engaged"
        scope: tuple[str, ...] = await self._stop_scope(entry.thread_id)
        if stopped_between(marks, self._stop_marks(), self._chat_stops, scope):
            return "the owner stopped the chat"
        if not can_resume(old, await self._newest_run_id(entry.thread_id)):
            return "it is no longer the chat's newest run"
        if await held_by_owner(self._runtime.store, old.id):
            return "the owner held it with a ✋ (item 4288)"
        kept = await plan_limit_resumes.entry_of(self._runtime.store, entry.run_id)
        return "the owner cancelled it" if kept is None or kept.dropped else None

    async def _fire_plan_resume(self, entry: plan_limit_resumes.PlanLimitResume, marks: StopMarks, now: float) -> bool:
        """Go on with the claimed ``entry``, marked automatic (item 4066), unless the owner took the task back
        meanwhile (read again here, and once more by the start itself). A waiting message takes nothing back: the
        queue is let go after the run. A restart that refuses puts the entry back unclaimed. A run a cut call holds
        back (:func:`dotagent.agent.resume.held_back`), its own or a helper's, or whose history cannot be read, waits
        for the owner, who is told (items 4155, 4209 and 4221).
        Whether it went on."""
        store: Store = self._runtime.store
        calls: tuple[InterruptedCall, ...] = ()
        held: list[str] = []
        try:
            with _decoding(entry.run_id):
                old: RunRecord = await store.get_run(entry.run_id)
                why: str | None = await self._plan_resume_taken_back(entry, old, marks)
                if why is None:
                    calls = await interrupted_calls(self._runtime, old)
                    helpers: tuple[InterruptedCall, ...] = await helpers_cut_calls(self._runtime, old)
                    held = list(dict.fromkeys(call.tool for call in (*calls, *helpers) if held_back(call)))
                    why = await self._plan_resume_taken_back(entry, old, marks)
        except NotFoundError:
            why = "its chat was deleted"
        except UnreadableRowError as error:
            log.warning("plan_limit_resume_unreadable", run_id=entry.run_id, error=str(error.context["error"]))
            await self._hold_plan_resume(entry, _PLAN_UNREADABLE)
            return False
        if why is not None:
            log.info("plan_limit_resume_dropped", run_id=entry.run_id, why=why)
            await self._forget_plan_resume(entry)
            return False
        if held:
            log.info("plan_limit_resume_held_back", run_id=entry.run_id, tools=held)
            await self._hold_plan_resume(entry, _PLAN_HELD_BACK)
            return False
        await self._runtime.bus.emit(
            entry.run_id,
            plan_limit_resumes.AUTO_RESUMED_EVENT,
            {"from_run_id": entry.run_id, "count": entry.count + 1},
            True,
        )
        try:
            with _decoding(entry.run_id):
                run: RunRecord = await self._resume(old, calls, True)
        except RestartingError as exc:
            # A drain refused the start: the entry goes back unclaimed for the next daemon.
            log.info("plan_limit_resume_kept_for_restart", run_id=entry.run_id, error=exc.message)
            async with self._plan_resume_lock:
                await plan_limit_resumes.unclaim(store, entry.run_id)
            return False
        except StartStopped as exc:
            log.info("plan_limit_resume_dropped", run_id=entry.run_id, why=exc.message)
            await self._forget_plan_resume(entry)
            return False
        except DotError as exc:
            await self._plan_resume_failed(entry, now, exc)
            return False
        # The queue first: a crash between the two leaves an entry whose run is no longer the newest, which goes, and
        # not a queue that waits for the owner. A Stop since the tick began keeps its hold.
        if not await self.stopped_since_entry(entry.thread_id):
            await store.release_hold(entry.thread_id, "owner")
        await self._forget_plan_resume(entry)
        log.info("plan_limit_resume_started", run_id=run.id, from_run_id=entry.run_id, count=entry.count + 1)
        return True

    async def _forget_plan_resume(self, entry: plan_limit_resumes.PlanLimitResume) -> None:
        """Take out the claimed ``entry``: its chat no longer says that the task goes on."""
        async with self._plan_resume_lock:
            await plan_limit_resumes.forget(self._runtime.store, entry.run_id)
        await self._runtime.store.bump_thread_revision(entry.thread_id)

    async def _hold_plan_resume(self, entry: plan_limit_resumes.PlanLimitResume, why: str) -> None:
        """Leave ``entry``'s run to the owner and tell them ``why`` (item 4209). The run is marked, so that a helper's
        late report does not wake its chat (:meth:`_wakes_after`); its queue is not held for that, which would keep a
        message sent after the run that goes on. The start is dropped before the owner is told: a daemon cut while it
        tells them does not start the run later."""
        await self._runtime.bus.emit(entry.run_id, plan_limit_resumes.HELD_EVENT, {}, True)
        async with self._plan_resume_lock:
            await plan_limit_resumes.drop(self._runtime.store, (entry.run_id,), (), False)
        await self._tell_not_resumed(entry, why)
        await self._forget_plan_resume(entry)

    async def _leave_plan_resume(self, entry: plan_limit_resumes.PlanLimitResume, why: str) -> None:
        """Take out ``entry``, whose run does not go on by itself, and tell the owner ``why``: it waits for them."""
        await self._forget_plan_resume(entry)
        await self._tell_not_resumed(entry, why)

    async def _tell_not_resumed(self, entry: plan_limit_resumes.PlanLimitResume, why: str) -> None:
        await tell_owner(self._runtime.bus, "Görev devam edemedi", why, f"#/runs/{entry.run_id}", "system", "")

    @asynccontextmanager
    async def _overtaking_plan_resumes(self, thread_id: str | None, source: str) -> AsyncIterator[None]:
        """While a run of ``source`` starts in the chat ``thread_id``: one that waits there for the plan's reset no
        longer goes on by itself (4066), read from the store so another process's entry drops too. A start that is
        refused leaves it waiting; else the owner is told when no message of theirs started the run (item 4155): a
        schedule's in their chat, say. A resume is excepted, told by its source, not by what it resumes (a new message
        after a failed run goes on from one too)."""
        entries: list[plan_limit_resumes.PlanLimitResume] = []
        if thread_id is not None and source != RESUME_SOURCE:
            stored: dict[str, plan_limit_resumes.PlanLimitResume] = await plan_limit_resumes.stored(self._runtime.store)
            entries = [entry for entry in stored.values() if entry.thread_id == thread_id and not entry.dropped]
            if entries or thread_id in self._plan_arming:
                await self._drop_plan_resumes((), (thread_id,), False)
        before: list[tuple[int, ...]] = [self._plan_drops_of(entry.run_id, entry.thread_id) for entry in entries]
        try:
            yield
        except DotError:
            for entry, drops in zip(entries, before, strict=True):
                await self._keep_plan_resume(entry, drops)
            raise
        if source in _NOBODY_STARTED or source in _CARRIED_SOURCES:
            for entry in entries:
                await self._tell_not_resumed(entry, _PLAN_OVERTAKEN)

    async def _plan_resume_failed(self, entry: plan_limit_resumes.PlanLimitResume, now: float, error: DotError) -> None:
        """A start of ``entry`` that failed is tried again, :data:`MOST_RETRIES` times at most; then the entry goes
        and the owner is told. One the owner took back meanwhile goes without a word."""
        store: Store = self._runtime.store
        log.warning(
            "plan_limit_resume_not_started",
            run_id=entry.run_id,
            failures=entry.failures + 1,
            error=error.message,
            context=error.context,
        )
        kept = await plan_limit_resumes.entry_of(store, entry.run_id)
        taken_back: bool = kept is None or kept.dropped
        if not taken_back and entry.failures < plan_limit_resumes.MOST_RETRIES:
            async with self._plan_resume_lock:
                await plan_limit_resumes.try_again(store, entry.run_id, now + plan_limit_resumes.RETRY_S)
            await store.bump_thread_revision(entry.thread_id)
            return
        if taken_back:
            await self._forget_plan_resume(entry)
            return
        why: str = (
            "Sohbetin modeli yanıt veremiyor" if isinstance(error, ModelUnavailableError) else "Yeni iş başlatılamadı"
        )
        await self._leave_plan_resume(entry, f"{why}. Sohbetten “Şimdi sürdür” ile devam ettirebilirsin.")

    async def _refuse_dropped_resume(self, resumed: Resumption | None) -> None:
        """Refuse the run that goes on by itself once its task was taken back since its entry was claimed (item
        4066): a cancel notes no stop, so it is looked for here, right before the run is stored."""
        if resumed is None:
            return
        entry = await plan_limit_resumes.entry_of(self._runtime.store, resumed.from_run_id)
        if entry is not None and entry.dropped:
            raise StartStopped(
                "the owner took the task back while the run was being started, so it did not start",
                {"run_id": resumed.from_run_id},
            )

    async def hold_queues_left_without_a_run(self) -> int:
        """Hold for the owner the queue of every chat that has queued messages and no run at work, once the daemon's
        start has resumed what it resumes (item 2716): a run the daemon's stop cut that was not resumed (a messaging
        app's, a schedule's or a ``dotx`` command's, a helper's, one with a call held back, or any with
        ``[agent] resume = "off"``) ends nothing done, so nothing would drain its queue. The page shows Resume, as
        for a run that failed. A queue the restart fence refused, or that was queued under it, is drained instead
        (item 3439): no run of its chat was cut, so nothing waits for the owner. Returns the number of queues
        held."""
        store: Store = self._runtime.store
        held: int = 0
        for thread_id in await store.queued_threads():
            newest: RunRecord | None = await self._newest_readable_run(thread_id)
            if await store.take_restart_drain(thread_id):
                # Drained after the fence's lift; a queue held for the owner, or behind a resumed run, stays as it
                # is and moves on as that hold or run ends.
                await self._drain(thread_id, None if newest is None else newest.id)
                continue
            if await store.queue_held(thread_id):
                continue
            if newest is not None and newest.status in WORKING_STATUSES:
                continue
            await store.hold_queue(thread_id, "owner")
            log.info("queue_held_without_a_run", thread_id=thread_id)
            held += 1
        return held

    def cancel(self, run_id: str) -> None:
        """Stop the run ``run_id``. Its task is cancelled once: a second cancel (another Stop, the emergency stop, the
        shutdown) would cut or abandon the cleanup the first set going (item 3659)."""
        handle: RunHandle = self._handle(run_id)
        first: bool = not handle.cancel.is_set()
        handle.cancel.set()
        self._runtime.approvals.release_run(run_id)
        if first:
            handle.task.cancel()

    async def stop(self, run_id: str) -> None:
        """Stop the run ``run_id``, as the Stop of the pages asks: a run of this process is cancelled (:meth:`cancel`),
        and the process that lives and drives one of the others (a ``dotx`` command, :meth:`elsewhere_run_ids`) is
        asked to, which it does within ``ASK_CHECK_S`` (:meth:`_answer_asks`). A run that is still being launched (its
        ``run_queued`` was told and its handle is not registered yet, item 2716) is waited for first, as :meth:`wait`
        does: a Stop in that moment is no "not active", which the phone takes for a run already over. What was on its
        way to the run's chat before the Stop starts no run there after it (item 3823), also when the run itself was
        still being launched: its start finds the Stop then and ends it. Raises ``RunConflict`` for a run that is not
        at work."""
        try:
            await self._stop_one(run_id)
        finally:
            await self._drop_after_stop((run_id,), (), False)

    async def _stop_one(self, run_id: str) -> None:
        """:meth:`stop` without the drop of the run's auto-resume, which follows it. The stop is noted before anything
        is waited for, also on the chat of a run that has just ended (:meth:`_stop_run`)."""
        at_work: RunHandle | _Launching | None = self._handles.get(run_id) or self._launching.get(run_id)
        if at_work is not None:
            self._note_stop(at_work.thread_id)
        await self._stop_run(run_id)

    async def _drop_after_stop(self, run_ids: Collection[str], thread_ids: Collection[str], everything: bool) -> None:
        """Drop the auto-resumes a Stop took back (item 4066), once the Stop has done its work: a store that refuses
        is logged and the Stop stands."""
        try:
            await self._drop_plan_resumes(run_ids, thread_ids, everything)
        except (DotError, sqlite3.Error) as error:
            log.error(
                "plan_limit_resume_not_dropped",
                run_ids=list(run_ids),
                thread_ids=list(thread_ids),
                everything=everything,
                error=str(error),
                error_type=type(error).__name__,
            )

    async def _stop_run(self, run_id: str) -> None:
        """:meth:`stop`, for what goes on in the run's chat itself once it has ended: a message sent now, a move."""
        launching: _Launching | None = self._launching.get(run_id)
        if launching is not None:
            await launching.over.wait()
            if await self._stopped_at_its_start(run_id):
                return
        ended_on: str | None = self._ends_to_follow.get(run_id)
        if ended_on is not None:
            # The run has ended and what its chat does next is on its way: the Stop holds that.
            self._note_stop(ended_on)
            await self._hold_for_owner(ended_on)
        if run_id in self._elsewhere and run_id not in self._handles:
            await self._runtime.store.ask_stop(run_id)
            log.info("run_stop_asked", run_id=run_id)
            return
        self.cancel(run_id)

    async def _stopped_at_its_start(self, run_id: str) -> bool:
        """Whether the run ``run_id``, just launched, is ended already by a stop its own start found."""
        handle: RunHandle | None = self._handles.get(run_id)
        if handle is not None:
            return handle.cancel.is_set()
        return (await self._runtime.store.get_run(run_id)).status == "cancelled"

    async def stop_chat(self, thread_id: str) -> list[str]:
        """Stop every task of the chat ``thread_id`` (item 1984), the chat's own run and each of its lanes' (a lane
        names its chat), as the Stop of each would (:meth:`stop`): each task's queued messages are held for the owner,
        also those behind a run that has just ended (item 3722), and nothing that was being started on the chat starts.
        Returns the runs asked to stop; a run that ended meanwhile is left out."""
        self._note_stop(thread_id)
        store: Store = self._runtime.store
        thread: ThreadRecord = await store.get_thread(thread_id)
        chat_id: str = thread_id if thread.lane_of is None else thread.lane_of
        if chat_id != thread_id:
            self._note_stop(chat_id)
        stopped: list[str] = []
        task_threads: tuple[str, ...] = (chat_id, *await store.lanes_of(chat_id))
        try:
            for task_thread in task_threads:
                await self._hold_for_owner(task_thread)
                newest: list[RunRecord] = await store.list_runs(1, task_thread)
                if not newest or newest[0].status not in WORKING_STATUSES:
                    continue
                try:
                    await self._stop_one(newest[0].id)
                except RunConflict as exc:
                    log.info("chat_stop_run_ended", thread_id=chat_id, run_id=newest[0].id, reason=exc.message)
                    continue
                stopped.append(newest[0].id)
            # The agents a lead let go on and then ended done (item 2893) are in no chat's newest run: Stop ends
            # them too.
            stopped.extend(await self._stop_detached_in({chat_id, *await store.lanes_of(chat_id)}))
        finally:
            await self._drop_after_stop((), task_threads, False)
        log.info("chat_stopped", thread_id=chat_id, runs=stopped)
        return stopped

    def _watch_asks(self) -> None:
        """Read the asks of other processes (:meth:`_answer_asks`) from this process's first run at work on."""
        if self._asks is None:
            self._asks = asyncio.create_task(self._answer_asks(), name="asks")

    async def _answer_asks(self) -> None:
        """While this process drives runs, every ``ASK_CHECK_S``: stop those another process asked to stop
        (:meth:`stop`), and wake the questions of theirs that a person answered there
        (``ApprovalBroker.take_stored_decisions``). A read the store refuses is logged, and the next goes on; once
        this process has no run, or the loop ended otherwise, the next run starts it again."""
        store: Store = self._runtime.store
        try:
            while self._handles:
                await asyncio.sleep(ASK_CHECK_S)
                try:
                    asked: list[str] = await store.stops_asked(self.active_run_ids())
                    # The runs the owner's emergency stop asked to end as one (item 553), among those asked to stop.
                    marked: set[str] = set(_emergency_marks(await store.kv_get(EMERGENCY_ASKS_KEY))) if asked else set()
                    for run_id in asked:
                        if run_id in self._handles and run_id in marked:
                            log.info("run_ended_by_the_emergency_stop_as_asked", run_id=run_id)
                            self.end_by_emergency_stop(run_id)
                        elif run_id in self._handles:
                            log.info("run_stopped_as_asked", run_id=run_id)
                            self.cancel(run_id)
                    if asked:
                        await store.forget_stops(asked)
                        if marked & set(asked):
                            await store.kv_update(EMERGENCY_ASKS_KEY, partial(_unmarked, run_ids=tuple(asked)))
                    await self._runtime.approvals.take_stored_decisions()
                except DotError as exc:
                    log.warning("asks_not_read", error=exc.message, context=exc.context)
                except sqlite3.Error as exc:
                    log.warning("asks_not_read", error=str(exc), error_type=type(exc).__name__)
        finally:
            self._asks = None

    async def emergency_stop(self) -> list[str]:
        """Stop every active run as the owner's emergency stop: each ends with :data:`RESULT_EMERGENCY_STOPPED`; a
        run being stored meanwhile ends so once it is registered (:meth:`_register_run`), one still in its checks does
        not start, every queued message is held for the owner (item 3722), and a chat's note being written ends
        (item 4275). The runs of this process end at once; those of the ``dotx`` commands that drive runs in other
        processes (:meth:`elsewhere_run_ids`) are asked to end so, and their process does within ``ASK_CHECK_S``
        (:meth:`_answer_asks`, item 553). Returns the ids of the runs stopped or asked to stop."""
        self._stops += 1
        active: list[str] = self.active_run_ids()
        for run_id in active:
            self.end_by_emergency_stop(run_id)
        self._runtime.notes_ahead.stop_all()
        for listening in self._listening:
            listening.cancel()
        # What a run typed into a terminal and the program has not read yet would be typed after the stop, and what a
        # run left running there would go on (item 683).
        # The runs of other processes are stopped even when closing a terminal fails; that failure is raised after
        # them.
        elsewhere: list[str] = [run_id for run_id in self.elsewhere_run_ids() if run_id not in self._handles]
        try:
            # First, before the end of a run just cancelled can let go a message that waits for a free task.
            for thread_id in await self._runtime.store.queued_threads():
                await self._hold_for_owner(thread_id)
        finally:
            try:
                await self._close_terminals_then_ask(elsewhere)
            finally:
                await self._drop_after_stop((), (), True)
        return [*active, *elsewhere]

    async def _close_terminals_then_ask(self, elsewhere: Sequence[str]) -> None:
        """The emergency stop's end of the terminals and its ask of the other processes (:meth:`emergency_stop`)."""
        try:
            closed: int = await self._runtime.terminals.close_all()
            if closed:
                log.info("emergency_stop_closed_terminals", sessions=closed)
        finally:
            await self._ask_to_end_by_emergency_stop(elsewhere)

    def _stop_marks(self) -> StopMarks:
        """The stops so far."""
        return StopMarks(emergencies=self._stops, chats=self._chat_stop_count, epoch=self._stops_epoch)

    def _note_stop(self, thread_id: str) -> None:
        """Note a stop of the chat or the thread ``thread_id``, before anything awaits."""
        self._chat_stop_count += 1
        self._chat_stops[thread_id] = self._chat_stop_count

    @contextmanager
    def _entering(self, entered: StopMarks) -> Iterator[None]:
        """Judge what the current task starts from here on against the stops in ``entered`` (item 3722). The outermost
        place a task entered counts: a start that goes through several of them is held by a stop since the first."""
        task: asyncio.Task[object] | None = asyncio.current_task()
        if task in self._entered:
            yield
            return
        self._entered[task] = entered
        try:
            yield
        finally:
            del self._entered[task]

    def hold_on_the_way(self, thread_id: str, keys: Sequence[str]) -> None:
        """Take the messages of ``keys``, sent to ``thread_id``, for sent before the Stop about to be made (item 3918):
        the phone sends a Stop beside its messages, so it can overtake one. The stop is noted here, so the message
        finds it also when the run to stop is over by now or driven by another process (item 3921)."""
        if not keys:
            return
        for key in keys:
            self._stopped_on_the_way.setdefault(key, self._stop_marks())
        self._note_stop(thread_id)
        for old in list(self._stopped_on_the_way)[:-_ON_THE_WAY_KEPT]:
            del self._stopped_on_the_way[old]

    @contextmanager
    def sending(self, key: str | None) -> Iterator[None]:
        """Take all the current task does for one message the owner sent as one start: a stop that comes while the main
        model still says where the message goes holds the message, wherever it goes then (item 3823), and so does one
        that overtook the message ``key`` (:meth:`hold_on_the_way`)."""
        # Kept after it is read: a message whose first try failed comes again under its key (item 3921).
        overtaken: StopMarks | None = None if key is None else self._stopped_on_the_way.get(key)
        with self._entering(self._stop_marks() if overtaken is None else overtaken):
            yield

    def _entered_marks(self) -> StopMarks:
        """The stops as the current task read them where it entered; for a start that entered nowhere before, now."""
        return self._entered.get(asyncio.current_task(), self._stop_marks())

    async def _stop_scope(self, thread_id: str | None) -> tuple[str, ...]:
        """The threads whose stops hold a start on ``thread_id``: itself and the chat it is a lane of; none for a new
        chat."""
        return () if thread_id is None else (thread_id, await self._chat_of(thread_id))

    async def stopped_since_entry(self, thread_id: str) -> bool:
        """Whether a stop since the current task entered holds what it would start on ``thread_id``. The daemon's own
        shutdown is no such stop: it leaves the queues to the next start."""
        entered: StopMarks = self._entered_marks()
        if entered == self._stop_marks():
            return False
        scope: tuple[str, ...] = await self._stop_scope(thread_id)
        return stopped_between(entered, self._stop_marks(), self._chat_stops, scope)

    def _refuse_stopped_start(self, entered: StopMarks, scope: Sequence[str], thread_id: str | None) -> None:
        """Refuse a start that entered at ``entered`` once a stop holds it, or the daemon shuts down: that refusal is a
        restart's (item 3439), so that a message is kept for the next start and not held for the owner."""
        context: JsonObject = {} if thread_id is None else {"thread_id": thread_id}
        if stopped_between(entered, self._stop_marks(), self._chat_stops, scope):
            raise StartStopped("a stop came while the run was being started, so it did not start", context)
        if self._stopping:
            raise RestartingError("Dot is restarting: send this again in a moment", context)

    def _end_stopped_start(self, run_id: str, entered: StopMarks, scope: Sequence[str]) -> bool:
        """End the run just registered when the daemon shuts down or a stop came while it was stored; whether it was.
        Nothing awaits between its registration and this, so it goes no further than its first wait."""
        if entered.emergencies != self._stops:
            log.info("run_stopped_by_an_emergency_stop_at_its_start", run_id=run_id)
            self.end_by_emergency_stop(run_id)
            return True
        if self._stopping or stopped_between(entered, self._stop_marks(), self._chat_stops, scope):
            log.info("run_stopped_at_its_start", run_id=run_id)
            self.cancel(run_id)
            return True
        return False

    async def _hold_for_owner(self, thread_id: str) -> None:
        """Hold the queued messages of ``thread_id`` for the owner, as a stop does; a wait for a free task (item 2012)
        becomes the owner's too, so that no task's end starts it."""
        store: Store = self._runtime.store
        if await store.queue_hold_reason(thread_id) == "tasks" or await store.list_queued(thread_id):
            await store.hold_queue(thread_id, "owner")
            await self._queue_changed(thread_id, None, None, None)

    async def _ask_to_end_by_emergency_stop(self, run_ids: Sequence[str]) -> None:
        """Ask the processes that drive ``run_ids`` to end them as the emergency stop: the runs are marked
        (:data:`EMERGENCY_ASKS_KEY`) before they are asked to stop, so that the ask is never read without its mark. A
        store that refuses is logged, and the plain Stop of the owner's pages is what is left."""
        if not run_ids:
            return
        store: Store = self._runtime.store
        now: float = time.time()
        try:
            await store.kv_update(EMERGENCY_ASKS_KEY, lambda raw: _marked(raw, run_ids, now))
            for run_id in run_ids:
                await store.ask_stop(run_id)
        except DotError as exc:
            log.error("emergency_stop_not_asked", run_ids=list(run_ids), error=exc.message, context=exc.context)
        except sqlite3.Error as exc:
            log.error("emergency_stop_not_asked", run_ids=list(run_ids), error=str(exc), error_type=type(exc).__name__)

    def end_by_emergency_stop(self, run_id: str) -> None:
        """End the run ``run_id`` as the owner's emergency stop, when it is still active."""
        if run_id in self._handles:
            self._emergency.add(run_id)
            self.cancel(run_id)

    def cut_off(self, run_id: str) -> None:
        """End the run ``run_id``, when it is still active, as cut off by the end of the ``dotx`` command that drives it
        (its terminal was closed, or it got SIGTERM): unlike the owner's stop, it can be resumed (:meth:`resume`)."""
        if run_id in self._handles:
            self._cutting.add(run_id)
            self.cancel(run_id)

    def held(self, run_id: str) -> bool:
        """Whether the user holds the run (took its browser over); false for a run that is not active."""
        handle: RunHandle | None = self._handles.get(run_id)
        return handle is not None and handle.gate.held

    async def take_over(self, run_id: str, source: str) -> str | None:
        """Hold the run at its next tool call and bring its tab to the front, in the daemon's browser, for the user to
        use the browser themselves; returns the tab's address, ``None`` when the run has no tab. Refused when the
        browser has no window (``[browser] headless``), when the run is not active or when it is held already."""
        if self._runtime.config.browser.headless:
            raise RunConflict(
                "the browser is headless, so there is no window to take over; set [browser] headless = false",
                {"run_id": run_id},
            )
        handle: RunHandle = self._handle(run_id)
        browser: BrowserSession = self._runtime.browser
        handle.gate.hold()
        # A run held on the Mac may be used from a screen as well (item 475): its hold is the screen's too, kept from
        # the moment the run is held, so that an end that comes meanwhile ends it.
        self._holds[run_id] = _Hold(hold=ScreenHold(False), browser=browser)
        try:
            # Together: a tab that may not come to the front is not opened again from its address either, which would
            # lose what the run had on the page.
            with browser.handing_over():
                await self._clean_for_owner(run_id, browser, handle.thread_id)
                url: str | None = await browser.focus(handle.thread_id)
        except BaseException:
            # No tab came to the front for the user: the run goes on.
            self._end_hold(run_id, handle.thread_id)
            handle.gate.release()
            raise
        await self._runtime.bus.emit(run_id, TAKEOVER_EVENT, {"source": source, "url": url}, True)
        return url

    async def take_over_on_screen(self, run_id: str, source: str, via_reach_name: bool) -> str | None:
        """Hold the run at its next tool call for the owner to use its page from the screen that shows it (item 470),
        a phone's too: the same hold as :meth:`take_over`, but nothing is brought to the front of a Mac the owner may
        be away from, so a browser without a window is held as well. ``via_reach_name`` says whether the request came
        by a name of ``[server] reach`` rather than this Mac's loopback: a hint for the record, never a decision.
        Refused when ``[browser] remote_input`` is off, when the run is not active or when it is held already."""
        handle: RunHandle = self._handle(run_id)
        browser: BrowserSession = self._runtime.browser
        if not browser.config.remote_input:
            raise RunConflict(
                "using the page from the screen is switched off: [browser] remote_input, in "
                "Settings › Access › Browser",
                {"run_id": run_id},
            )
        handle.gate.hold()
        self._holds[run_id] = _Hold(hold=ScreenHold(True), browser=browser)
        try:
            with browser.handing_over():
                await self._clean_for_owner(run_id, browser, handle.thread_id)
        except BaseException:
            # The owner can use no page of the run: the run goes on.
            self._end_hold(run_id, handle.thread_id)
            handle.gate.release()
            raise
        url: str | None = browser.current_url(handle.thread_id)
        await self._runtime.bus.emit(
            run_id,
            TAKEOVER_EVENT,
            {"source": source, "url": url, "by": "screen", "via_reach_name": via_reach_name},
            True,
        )
        return url

    async def _clean_for_owner(self, run_id: str, browser: BrowserSession, thread_id: str) -> None:
        """Give the owner a page no script of the run runs in (:meth:`BrowserSession.clean_for_owner`, item 554): they
        take the run over to type what it may not, and a script it ran may have left a listener that copies it. A page
        that could not be given so is logged, and the takeover goes on: the page is theirs to use."""
        try:
            await browser.clean_for_owner(thread_id)
        except BrowserError as error:
            log.warning("takeover_page_not_cleaned", run_id=run_id, error=error.message)

    async def send_input(self, run_id: str, batch: InputBatch) -> InputResult:
        """Do the owner's input on the page of a run they hold (item 470), as the run's browser does it
        (:meth:`BrowserSession.send_input`), counted in the hold for the hand-back's record. Refused when the run is
        not held, its browser has no page, a step of it is still going after a moment, or ``[browser] remote_input``
        is off."""
        handle: RunHandle = self._handle(run_id)
        held: _Hold | None = self._holds.get(run_id)
        if held is None or not handle.gate.held:
            raise RunConflict("the run is not taken over", {"run_id": run_id})
        return await held.browser.send_input(handle.thread_id, batch.events, held.hold)

    async def hand_back(self, run_id: str, source: str) -> float:
        """Let the run go on after a takeover; returns how long it was held. Refused when it is not held. Nothing is
        waited for (item 479): the hold ends, so that no batch of the owner's input begins after, and a button their
        input left down is let go before the run's next step takes the page, by the last batch under way or here. The
        event of a hold the owner used the page in from the screen counts what they did there (item 470), the batches
        under way included, never what they typed."""
        handle: RunHandle = self._handle(run_id)
        if not handle.gate.held:
            raise RunConflict("the run is not taken over", {"run_id": run_id})
        held: _Hold | None = self._end_hold(run_id, handle.thread_id)
        used: InputTally = NO_INPUT if held is None else held.hold.tally
        held_s: float = handle.gate.release()
        data: JsonObject = {"source": source, "held_s": round(held_s, 1)}
        if held is not None and (held.hold.on_screen or used != NO_INPUT):
            data["inputs"] = {"clicks": used.clicks, "scrolls": used.scrolls, "typed": used.typed}
        await self._runtime.bus.emit(run_id, HANDBACK_EVENT, data, True)
        return held_s

    def _end_hold(self, run_id: str, thread_id: str) -> _Hold | None:
        """End the owner's hold of the run, when there is one (item 479): no batch of their input begins after, and
        what it left pressed is let go (:meth:`_let_go`); the hold, with what its input did, for the record."""
        held: _Hold | None = self._holds.pop(run_id, None)
        if held is not None:
            held.hold.end()
            self._let_go(run_id, thread_id, held)
        return held

    def _let_go(self, run_id: str, thread_id: str, held: _Hold) -> None:
        """Let go of what the owner's input left pressed, now that their hold is over (item 479), unless a batch of it
        is under way, which does it as it ends: in a task of its own, so that neither the hand-back nor the run's end
        waits on a page. Its first step takes the page's lock, ahead of the run's next step, which the hand-back lets go
        on after it."""
        pressed: frozenset[Pressed] = held.hold.take_release()
        if not pressed:
            return
        task: asyncio.Task[None] = asyncio.create_task(self._letting_go(run_id, thread_id, held.browser, pressed))
        self._releases.add(task)
        task.add_done_callback(self._releases.discard)

    async def _letting_go(
        self, run_id: str, thread_id: str, browser: BrowserSession, pressed: frozenset[Pressed]
    ) -> None:
        try:
            await browser.let_go_of_pressed(thread_id, pressed)
        except BrowserError as error:
            # The page went away or does not answer: the hold is over all the same, and nobody waits on it.
            log.warning("screen_input_release_failed", run_id=run_id, error=error.message)

    def instructions_of(self, run_id: str) -> tuple[str, ...]:
        """What the reviewer of the run ``run_id`` under way takes as the owner's instructions; none for a run that
        is not under way."""
        handle: RunHandle | None = self._handles.get(run_id)
        return () if handle is None else handle.gate.instructions

    async def wait(self, run_id: str) -> RunRecord:
        """Block until the run is over (returns immediately for runs that already ended). A run stored but not yet
        registered is waited for too: its launch first, then its end; a caller that read its id from the store in
        between was handed it still queued."""
        launching: _Launching | None = self._launching.get(run_id)
        if launching is not None:
            await launching.over.wait()
        handle: RunHandle | None = self._handles.get(run_id)
        if handle is not None:
            await handle.finished.wait()
        return await self._runtime.store.get_run(run_id)

    async def save_held_note(self, run_id: str, index: int) -> Replacing:
        """Save a note a scheduled task, a watcher's task or a helper held for the owner (item 1865, see
        :func:`dotagent.agent.held_notes.save_held_note`)."""
        return await save_held_note(self._runtime, self._deciding, run_id, index)

    async def dismiss_held_note(self, run_id: str, index: int) -> None:
        """Dismiss a note a run held for the owner (see :func:`dotagent.agent.held_notes.dismiss_held_note`)."""
        await dismiss_held_note(self._runtime, self._deciding, run_id, index)

    async def shutdown(self) -> None:
        """Stop every live run. They end as cancelled with a result that says the daemon shut down, so the owner can
        tell them from runs stopped by hand; their thread keeps everything up to the step they were in. A command in the
        background that ends from now on is told to no chat: the daemon's stop ends it too."""
        self._stopping = True
        self._runtime.approvals.keep_questions()
        self._runtime.terminals.unwatch(self)
        for waking in self._timed_wakes.values():
            waking.cancel()
        handles: list[RunHandle] = list(self._handles.values())
        for handle in handles:
            self.cancel(handle.run_id)
        await asyncio.gather(*(handle.finished.wait() for handle in handles))
        # A launch past its last check when the stop came registers its run yet, which ends as the shutdown does (item
        # 3722): waited for, so that its task is among those below.
        await asyncio.gather(*(launch.wait() for launch in self._launches.copy()))
        # Past its end a run still works on the store (the trace of its notes, its chat's queue): the store closes after
        # it, as a command's close waits for it (:meth:`finish_ended`). A run whose end was recorded before the stop
        # had its queue followed into a closed store ("Cannot operate on a closed database"), on a loaded runner.
        tails: list[asyncio.Task[None]] = list(self._drives.values())
        if tails:
            await asyncio.wait(tails)
        # The followers of helpers that worked on without their run see the daemon stop and tell nothing (item 1351).
        if self._followers:
            await asyncio.gather(*self._followers, return_exceptions=True)
        # The attempts of work orders, which the stop ended, are written down before the store closes (item 907).
        await self.desk.close()
        if self._asks is not None:
            self._asks.cancel()
        if self._listening:
            for listening in self._listening:
                listening.cancel()
            await asyncio.wait(set(self._listening))
        # The releases of what the owner's input left pressed are bounded: they end on their own (item 479).
        if self._releases:
            await asyncio.wait(list(self._releases))
        if self._owner is not None:
            # Its runs have ended: this process lets go of them.
            await asyncio.to_thread(self._owner.release)
            self._owner = None

    async def finish_ended(self) -> None:
        """Wait until the runs whose end is recorded are over: past its end a run still uses the store and the runtime
        (the trace of its notes, its tabs, the front of the Mac, its chat's queue), and a process that closed them
        under it would have that work fail (item 2443). A run still at work is left as it is: a second Ctrl-C leaves it
        to the daemon, which closes it as its command's death."""
        ending: list[asyncio.Task[None]] = [
            task for run_id, task in self._drives.items() if run_id not in self._handles
        ]
        if ending:
            await asyncio.wait(ending)

    def _forget_drive(self, run_id: str) -> None:
        """Forget the drive of the ended run ``run_id`` (its task's end, :meth:`_launch`); when it was this
        process's last, forget the stop counters and hop notices past :data:`_IDLE_COUNTERS_KEPT` (item 3102),
        which otherwise grow for the life of the process. Forgetting the counters moves ``_stops_epoch`` with
        them: the marks a start entered with (``route_message``, ``start_beside``) hold the epoch, so they still
        mismatch after a clear and the message is treated as stopped, as a Stop during the wait requires."""
        self._drives.pop(run_id, None)
        # The reports of a run whose end settled none: the store still names them, for the daemon's next start.
        self._handed.pop(run_id, None)
        if self._drives:
            return
        if len(self._chat_stops) > _IDLE_COUNTERS_KEPT:
            self._chat_stops.clear()
            self._stops_epoch += 1
        if len(self._hop_told) > _IDLE_COUNTERS_KEPT:
            self._hop_told.clear()

    def _forget_stopped_groups(self, run_id: str) -> None:
        """Forget the process groups told to the run that goes on from ``run_id`` (item 3102): called as that run
        is registered (:meth:`_register_drive`), so a launch that is refused keeps them for the retry and a run
        that starts tells them once."""
        self._stopped_groups.pop(run_id, None)

    def _register_drive(self, handle: RunHandle, opening: RunOpening) -> None:
        """Register the started run ``handle`` and its drive task (:meth:`_register_run`); the drive's end forgets it
        (:meth:`_forget_drive`). A run that goes on from another is told that run's stopped groups once, so they are
        forgotten here, at registration, and not when the resumption is built."""
        self._handles[handle.run_id] = handle
        self._handed.setdefault(handle.run_id, []).extend(opening.helper_reports)
        self._drives[handle.run_id] = handle.task
        handle.task.add_done_callback(lambda _: self._forget_drive(handle.run_id))
        if opening.resumed is not None:
            self._forget_stopped_groups(opening.resumed.from_run_id)

    def _handle(self, run_id: str) -> RunHandle:
        handle: RunHandle | None = self._handles.get(run_id)
        if handle is None and run_id in self._left_ends:
            raise RunConflict(
                "the run has ended; its end is stored as soon as the database takes it", {"run_id": run_id}
            )
        if handle is None:
            raise RunConflict("the run is not active", {"run_id": run_id})
        return handle

    async def _newest_run_id(self, thread_id: str) -> str | None:
        """The newest run still in the chat, ``None`` once a rewind took them all out (item 282)."""
        newest: list[RunRecord] = await self._runtime.store.list_runs(1, thread_id)
        return newest[0].id if newest else None

    async def _require_newest(self, thread_id: str, run_id: str) -> None:
        newest_run_id: str | None = await self._newest_run_id(thread_id)
        if newest_run_id != run_id:
            raise RunConflict(
                "the thread went on after the run to resume", {"run_id": run_id, "newest_run_id": newest_run_id}
            )

    async def _decide_kept(
        self, record: ApprovalRecord, approve: bool, source: str, note: str, proof: PaymentProof | None
    ) -> ApprovalRecord:
        """The owner's answer to a step a run kept for them (items 482, 483). "I did it" and the yes to a kept send
        carry the work on in the step's chat (:meth:`_carry_kept`). "Allow once" stores the yes unused, so that the
        step the run does again finds it. Either is stored first, told once the work was carried on, and taken back
        when it could not be, the card as it was (:meth:`_carry_stored`). Skip only closes it. A step past its time has
        lapsed, and is closed so."""
        now: float = time.time()
        if record.kept_until is not None and record.kept_until <= now:
            await self._runtime.approvals.lapse(record)
            raise RunConflict("this step was kept for you too long and has lapsed", {"approval_id": record.id})
        return await self._answer_kept(record, approve, source, note, now, proof)

    async def _answer_kept(
        self, record: ApprovalRecord, approve: bool, source: str, note: str, now: float, proof: PaymentProof | None
    ) -> ApprovalRecord:
        """Decide a kept step as :meth:`_decide_kept` says, at ``now``."""
        if not approve:
            return await self._runtime.approvals.resolve(record.id, False, source, note, None)

        def carry(answered: ApprovalRecord) -> Callable[[], Awaitable[str | None]]:
            # The answered card: it says when they answered, and the word of a check to pass holds from then.
            return partial(self._carry_kept, answered, source, note)

        if record.severity == "handoff" or is_kept_send(record.args):
            # A send of a chat of Dot's own initiative (item 922): no yes is stored for any run of the chat to find. The
            # run it reaches may do the step exactly as its card showed it, once; any other asks the owner again.
            if is_payment(record):
                # A payment's proof is judged once, as the yes is stored (item 2498), and its card opens again only on
                # the refusal that names why nothing was delivered: a lost yes over a second payment (item 3724).
                approved: ApprovalRecord = await self._runtime.approvals.approve_kept_payment(
                    record, source, note, proof
                )
                return await self._carry_stored(approved, carry(approved), RunConflict)
            answered: ApprovalRecord = await self._runtime.approvals.take_answer(record, True, source, note, proof)
            return await self._carry_stored(answered, carry(answered), Exception)
        hours: float = self._runtime.config.policy.permit_hours
        granted: ApprovalRecord = await self._runtime.approvals.grant(record, source, note, now + hours * 3600.0, proof)
        return await self._carry_stored(granted, carry(granted), Exception)

    async def _carry_kept(self, record: ApprovalRecord, source: str, note: str) -> str | None:
        """Tell the step's chat what the owner answered to a step kept for them (items 482, 483), in Dot's words
        (:func:`kept_answer_words`): the run working there reads them as the next thing it is told when it takes the
        answers of the run that kept it (:meth:`_takes_answers_of`), and otherwise a new run goes on from the goal of
        the run that kept it, starting tainted when that run ended tainted. With several tasks
        a chat, an answer given while another task works on the thread waits in its queue for the task that kept the
        step, as a question's answer does (items 1984, 2280). The words are Dot's: they clear no taint, and only the
        ``note`` the owner wrote is their instruction, which is all the new run's goal adds to the goal it goes on
        from.

        Returns the thread in whose queue the answer waits, ``None`` when a run took it. Whatever it raises, the answer
        reached nobody, and :meth:`_carry_stored` opens the card again for the errors its caller names, so nothing
        after a delivery here may raise."""
        # A step a delegated run kept is answered to the run at the top, which delegated it (item 485).
        asked: RunRecord = await self._root_of(record.run_id)
        said: str = note.strip()
        # A kept step goes to the run at work in its chat.
        active: RunHandle | None = self._active_on(asked.thread_id)
        if (
            active is not None
            and self._runtime.config.agent.chat_tasks > 1
            and not await self._takes_answers_of(active, asked)
        ):
            # Another task works on the thread now: the answer is the task's that kept the step, so it waits in the
            # thread's queue and starts that task's continuation once the run at work has ended (:meth:`_start_answer`),
            # as the answer to one of its questions does (item 1984); the run that goes on with the task takes it.
            waiting: QueuedMessage = await self._runtime.store.add_queued_answer(asked, record.id, said, source, ())
            log.info(
                "kept_step_handed_back",
                approval_id=record.id,
                run_id=active.run_id,
                delivered="queue",
                message_id=waiting.id,
            )
            return asked.thread_id
        if active is not None:
            try:
                self._hand_kept(active, record, said, source, await self._ended_tainted(asked.id))
            except asyncio.QueueShutDown:
                await active.finished.wait()
                return await self._carry_kept(record, source, note)
            log.info("kept_step_handed_back", approval_id=record.id, run_id=active.run_id, delivered="steer")
            return None
        newest: RunRecord = (await self._runtime.store.list_runs(1, asked.thread_id))[0]
        if newest.status in WORKING_STATUSES:
            raise RunConflict(
                "a run of another process is working on this thread; answer once it has ended",
                {"approval_id": record.id, "thread_id": asked.thread_id, "run_id": newest.id},
            )
        run: RunRecord = await self._launch_kept(record, asked, newest, source, said)
        log.info("kept_step_handed_back", approval_id=record.id, run_id=run.id, delivered="run")
        return None

    def _hand_kept(
        self, handle: RunHandle, record: ApprovalRecord, said: str, source: str, ended_tainted: bool
    ) -> None:
        """Give the run at work ``handle`` the owner's answer to the step ``record`` kept for them, with their words
        ``said``, as the next thing it is told: Dot's words, which vouch for nothing (item 482), and a kept send it may
        do once (item 922). It marks the run as the one that kept the step was when it ended (``ended_tainted``).
        Raises :class:`asyncio.QueueShutDown` when the run reads nothing more."""
        text, send_once = kept_answer_words(record, said)
        if is_kept_send(record.args):
            # The owner is there now: a send this run cannot do on their yes asks them rather than keeps another card
            # (the pre-push review of item 922).
            handle.gate.owner_answers_sends()
        if send_once is not None:
            handle.gate.allow_send_once(send_once)
        check: CheckToPass | None = check_of(record.args)
        if check is not None:
            handle.gate.ready_for_check(check, record.decided_at or time.time())
        handle.inbox.put_nowait(
            UserInput(
                text=text,
                files=(),
                question_id=record.id,
                vouches=False,
                taints=ended_tainted,
                said=said,
                answer=said,
                answered_by=source,
            )
        )

    async def _launch_kept(
        self, record: ApprovalRecord, asked: RunRecord, newest: RunRecord, source: str, said: str
    ) -> RunRecord:
        """Start the run that goes on from the goal of the run ``asked``, at the top of the one that kept the step
        ``record``, with the owner's answer to it and their words ``said``, on its thread, whose newest run is
        ``newest`` (items 482, 483), on its model (the main model when that run was a command schedule's firing,
        :func:`model_to_go_on_with`)."""
        text, send_once = kept_answer_words(record, said)
        # The goal, which the main model reads as the owner's, is theirs alone; the run reads Dot's words too.
        goal: str = asked.goal if said == "" else f"{asked.goal}\n\n{said}"
        opening: str = f"{asked.goal}\n\n{text}"
        run, handle = await self._launch(
            goal,
            asked.mode,
            model_to_go_on_with(asked.model),
            asked.thread_id,
            source,
            None,
            asked.effort,
            asked.speed,
            asked.approvals,
            asked.goal_mode,
            # It starts tainted when the run that kept the step, or the chat's last run, ended so; as the agent the
            # run that kept it ran as, within its bounds.
            RunOpening(
                text=opening,
                files=(),
                resumed=None,
                once=asked.once,
                carried=tuple(dict.fromkeys((asked.id, record.run_id, newest.id))),
                picks=NO_PICKS,
                owner_words=(*asked.owner_words, *typed_words(said)),
                goes_on=said == "",
                answers_run=asked.id,
            ),
            asked.agent_id,
        )
        # Given to the handle: a run that ended while starting is no longer listed, and a delivery must not fail.
        if send_once is not None:
            handle.gate.allow_send_once(send_once)
        check: CheckToPass | None = check_of(record.args)
        if check is not None:
            handle.gate.ready_for_check(check, record.decided_at or time.time())
        return run

    async def _root_of(self, run_id: str) -> RunRecord:
        """The run at the top of the delegations of ``run_id``: the run itself when nobody delegated it (item 485)."""
        run: RunRecord = await self._runtime.store.get_run(run_id)
        while run.parent_run_id is not None:
            run = await self._runtime.store.get_run(run.parent_run_id)
        return run

    async def lapse_kept(self, now: float) -> int:
        """Close the steps kept for the owner whose time is over at ``now`` (item 482); how many. It waits for an
        answer being given (:meth:`decide`), so that an "I did it" that started a run is not lapsed under it."""
        async with self._answering:
            due: list[ApprovalRecord] = await self._runtime.store.kept_due(now)
            for record in due:
                await self._runtime.approvals.lapse(record)
        return len(due)

    async def _tell_dismissed(self, question: ApprovalRecord) -> str | None:
        """Tell the run at work that asked ``question`` while it worked that the owner dismissed it (item 2457), so it
        picks itself and goes on instead of holding back what depends on it. A run that has ended is told nothing: the
        dismissal only closes the question, as a skip does. Returns None, as no dismissal waits in a queue."""
        asked: RunRecord = await self._runtime.store.get_run(question.run_id)
        active: RunHandle | None = self._active_on(asked.thread_id)
        if active is None or active.run_id != question.run_id:
            return None
        try:
            active.inbox.put_nowait(_dismissed_input(question))
        except asyncio.QueueShutDown:
            return None
        log.info("question_dismissed", approval_id=question.id, run_id=active.run_id)
        return None

    async def _carry_on(
        self, question: ApprovalRecord, source: str, answer: str, files: tuple[StoredAttachment, ...]
    ) -> str | None:
        """Deliver the answer to a question a run left (see :meth:`decide`), with its ``files``. A run whose end is
        being recorded reads nothing more: the answer waits until it has ended and then goes on as one that came after.
        It returns and raises as :meth:`_carry_kept` does."""
        asked: RunRecord = await self._runtime.store.get_run(question.run_id)
        if question.args.get(HOP_CARD_KEY) is not None and answer.strip().casefold() == HOP_CARD_ALLOW.casefold():
            # "Allow once": the owner's word begins a chain of its own. The run that asked and the run at work in its
            # chat, which the answer is handed to, count their next hand-off from 0; any other answer, "Stop" or
            # words of their own, leaves the count (item 1741, the review).
            for run_id in dict.fromkeys(
                (asked.id, *(handle.run_id for handle in [self._active_on(asked.thread_id)] if handle is not None))
            ):
                await self._runtime.store.set_run_hops(run_id, 0)
        # The answer to a question a run the owner watches left without waiting (item 508) does what the answer to one
        # it waits for does: it is their instruction, and it clears no mark of untrusted content, in the run at work or
        # in the run it starts, so the run's choice to wait never decides what the answer does to its trust. The answer
        # to one a run nobody answers left is the owner's message to the run, which restores it.
        vouches: bool = not can_ask_user(asked.source, asked.parent_run_id, asked.approvals)
        active: RunHandle | None = self._active_on(asked.thread_id)
        if (
            active is not None
            and self._runtime.config.agent.chat_tasks > 1
            and not await self._takes_answers_of(active, asked)
        ):
            # Another task works on the thread of the run that asked now (item 1984): the answer is the asker's, so it
            # waits in the thread's queue and starts the asker's continuation once that run has ended, as its next
            # message, rather than steer a run it was not for. The run that goes on with the asker's task takes it
            # (item 2280): the first of several answers starts it, and the others reach it as it works.
            waiting: QueuedMessage = await self._runtime.store.add_queued_answer(
                asked, question.id, answer, source, [file.id for file in files]
            )
            log.info(
                "question_answered",
                approval_id=question.id,
                run_id=active.run_id,
                delivered="queue",
                message_id=waiting.id,
            )
            return asked.thread_id
        if active is not None:
            try:
                tainted: bool = await self._ended_tainted(asked.id)
                active.inbox.put_nowait(_answer_input(question, asked, answer, source, tainted, files))
            except asyncio.QueueShutDown:
                await active.finished.wait()
                return await self._carry_on(question, source, answer, files)
            log.info("question_answered", approval_id=question.id, run_id=active.run_id, delivered="steer")
            return None
        newest: RunRecord = (await self._runtime.store.list_runs(1, asked.thread_id))[0]
        if newest.status in WORKING_STATUSES:
            # A run of another process (``dotx run``) works on the thread, and only that process can steer it.
            raise RunConflict(
                "a run of another process is working on this thread; answer the question once it has ended",
                {"approval_id": question.id, "thread_id": asked.thread_id, "run_id": newest.id},
            )
        run: RunRecord = await self._launch_answer(question, asked, newest, source, answer, vouches, files)
        log.info("question_answered", approval_id=question.id, run_id=run.id, delivered="run")
        return None

    async def _launch_answer(
        self,
        question: ApprovalRecord,
        asked: RunRecord,
        newest: RunRecord,
        source: str,
        answer: str,
        vouches: bool,
        files: tuple[StoredAttachment, ...],
    ) -> RunRecord:
        """Start the continuation of the run ``asked`` with the owner's ``answer`` and its ``files`` to its
        ``question``, as a new run on its thread, whose newest run is ``newest``: with the goal of the run that asked
        and its choices."""
        text: str = _answer_text(question, answer)
        still: list[ApprovalRecord] = [
            left for left in await self._runtime.store.list_left_questions(asked.id) if left.tool == ASK_USER_TOOL
        ]
        # The goal, which the main model takes as the owner's words, holds their answer alone; the question, which
        # the run wrote, is in what the model reads first (the review of 2026-11-01).
        goal: str = f"{asked.goal}\n\n{_answer_said(answer)}"
        opening: str = f"{asked.goal}\n\n{text}{_still_open_note(still)}"
        run, _ = await self._launch(
            goal,
            asked.mode,
            model_to_go_on_with(asked.model),
            asked.thread_id,
            source,
            None,
            asked.effort,
            asked.speed,
            asked.approvals,
            asked.goal_mode,
            # One that vouches for nothing starts tainted when the run that asked, or the chat's last run, ended so,
            # as the run a kept step's answer starts does (item 482).
            RunOpening(
                text=opening,
                files=files,
                resumed=None,
                once=asked.once,
                carried=() if vouches else tuple(dict.fromkeys((asked.id, newest.id))),
                picks=NO_PICKS,
                owner_words=(*asked.owner_words, *answer_words(stored_options(question.args), answer)),
                answers_run=asked.id,
            ),
            # As the agent the run that asked ran as, within its bounds, as a resumed run is.
            asked.agent_id,
        )
        return run

    async def _carry_secret(self, record: ApprovalRecord, source: str) -> str | None:
        """Tell the chat of the run that left the secret card ``record`` that its secrets are saved (item 4040): the run
        working there reads it as the next thing it is told, and otherwise a new run goes on from the goal of the run
        that asked. The secrets are held for that run's chat, so it goes on there, also for a helper's card. The words
        are Dot's: they clear no taint and are no instruction of the owner's. A run of another process working on the
        thread reads the secrets with its next command and is told nothing: the save is never refused for it. It returns
        and raises as :meth:`_carry_kept` does."""
        asked: RunRecord = await self._runtime.store.get_run(record.run_id)
        active: RunHandle | None = self._active_on(asked.thread_id)
        if (
            active is not None
            and self._runtime.config.agent.chat_tasks > 1
            and not await self._takes_answers_of(active, asked)
        ):
            # Another task works on the thread now: the task that asked goes on once it has ended (item 1984).
            waiting: QueuedMessage = await self._runtime.store.add_queued_answer(asked, record.id, "", source, ())
            log.info("secret_handed_back", approval_id=record.id, delivered="queue", message_id=waiting.id)
            return asked.thread_id
        if active is not None:
            try:
                await self._hand_secret(active, record, source)
            except asyncio.QueueShutDown:
                await active.finished.wait()
                return await self._carry_secret(record, source)
            log.info("secret_handed_back", approval_id=record.id, run_id=active.run_id, delivered="steer")
            return None
        newest: RunRecord = (await self._runtime.store.list_runs(1, asked.thread_id))[0]
        if newest.status in WORKING_STATUSES:
            log.info("secret_handed_back", approval_id=record.id, run_id=newest.id, delivered="held_only")
            return None
        run: RunRecord = await self._launch_secret(record, asked, newest, source)
        log.info("secret_handed_back", approval_id=record.id, run_id=run.id, delivered="run")
        return None

    async def _hand_secret(self, handle: RunHandle, record: ApprovalRecord, source: str) -> None:
        """Tell the run at work ``handle`` that the secrets of the card ``record`` are saved, in Dot's words. The card's
        own line shows the owner's answer, so the pages draw no message for it. When what waited for the secret was
        asked for by voice, the run that takes it on asks as that one did, and it is marked as that one was when it
        ended. Raises :class:`asyncio.QueueShutDown` when the run reads nothing more."""
        tainted: bool = await self._ended_tainted(record.run_id)
        if await self._marked_spoken(record.run_id):
            await self._steered_by_voice(handle)
        # Another task at work in the chat is only told: its fill asks (item 4378).
        if await self._takes_answers_of(handle, await self._runtime.store.get_run(record.run_id)):
            await self._grant_card_fill(record, handle.run_id)
        handle.inbox.put_nowait(
            UserInput(
                text=saved_secret_words(record),
                files=(),
                question_id=record.id,
                vouches=False,
                taints=tainted,
                said="",
                answers_question=True,
                answered_by=source,
            )
        )

    async def _launch_secret(
        self, record: ApprovalRecord, asked: RunRecord, newest: RunRecord, source: str
    ) -> RunRecord:
        """Start the run that goes on from the goal of the run ``asked`` once the secrets of its card ``record`` are
        saved (item 4040), on its thread, whose newest run is ``newest``, with its choices. It starts tainted when the
        run that asked, or the chat's last run, ended so, asks as a run started by voice when that one did, and keeps
        the sandbox of one nobody started: the press gives a value, and no word on the work."""
        run, _ = await self._launch(
            asked.goal,
            asked.mode,
            model_to_go_on_with(asked.model),
            asked.thread_id,
            source,
            None,
            asked.effort,
            asked.speed,
            asked.approvals,
            asked.goal_mode,
            RunOpening(
                text=f"{asked.goal}\n\n{saved_secret_words(record)}",
                files=(),
                resumed=None,
                once=asked.once,
                carried=tuple(dict.fromkeys((asked.id, newest.id))),
                picks=NO_PICKS,
                owner_words=asked.owner_words,
                spoken=await self._marked_spoken(asked.id),
                unattended=await self._works_unattended(asked),
                goes_on=True,
                answers_run=asked.id,
            ),
            asked.agent_id,
        )
        await self._grant_card_fill(record, run.id)
        return run

    async def _grant_card_fill(self, record: ApprovalRecord, run_id: str) -> None:
        """Let the run ``run_id``, which the answer to the sign-in card ``record`` reaches, make the card's unasked
        fills (item 4378)."""
        card: SignInCard | None = sign_in_card(record.args)
        if card is not None:
            thread_id: str = (await self._runtime.store.get_run(record.run_id)).thread_id
            await asyncio.to_thread(grant_sign_in, thread_id, card.website, run_id)

    async def _start_answer(self, message: QueuedMessage, question_id: str) -> RunRecord:
        """Start a queued answer to the card ``question_id`` as the continuation of the task it is for, now that the run
        before it on the thread has ended: the answer to a question (item 1984, :meth:`_carry_on`) goes on from the run
        that asked, the answer to a step kept for the owner (:meth:`_carry_kept`) from the run at the top of the one
        that kept it, as each does when no run works there; a saved secret (:meth:`_carry_secret`) from the run that
        asked for it."""
        store: Store = self._runtime.store
        card: ApprovalRecord = await store.get_approval(question_id)
        asked: RunRecord = await self._asker_of(card)
        newest: RunRecord = (await store.list_runs(1, asked.thread_id))[0]
        run: RunRecord
        if card.severity == SECRET_SEVERITY and card.status == "approved":
            run = await self._launch_secret(card, asked, newest, message.source)
        elif card.kept_until is not None:
            run = await self._launch_kept(card, asked, newest, message.source, message.text)
        else:
            vouches: bool = not can_ask_user(asked.source, asked.parent_run_id, asked.approvals)
            files: tuple[StoredAttachment, ...] = await self._answer_files(message)
            run = await self._launch_answer(card, asked, newest, message.source, message.text, vouches, files)
        # The run has started: a fault while the others are handed to it leaves them in the queue, where Send now or
        # the queue's next turn reaches them, and never reads as the run not started, which would start it again.
        try:
            await self._hand_queued_answers(run, asked, message.id)
        except (DotError, sqlite3.Error) as exc:  # a read the database refuses raises its own error
            log.warning(
                "queued_answers_not_handed",
                run_id=run.id,
                thread_id=run.thread_id,
                error=str(exc),
                error_type=type(exc).__name__,
            )
        return run

    async def _takes_answers_of(self, handle: RunHandle, asked: RunRecord) -> bool:
        """Whether the run at work ``handle`` takes the answers to the questions the run ``asked`` left (item 2280):
        it is that run, or it goes on with its task (:func:`goes_on_from`), the run the first of several answers
        started."""
        if handle.run_id == asked.id:
            return True
        return goes_on_from(await self._runtime.store.get_run(handle.run_id), asked)

    async def _asker_of(self, card: ApprovalRecord) -> RunRecord:
        """The run whose task the answer to ``card`` goes on with: the run that asked a question, or the run at the top
        of the one that kept a step for the owner (item 485)."""
        if card.kept_until is not None:
            return await self._root_of(card.run_id)
        return await self._runtime.store.get_run(card.run_id)

    async def _answer_files(self, message: QueuedMessage) -> tuple[StoredAttachment, ...]:
        """The files of an answer that waited in the queue (item 4423)."""
        return await load_attachments(self._runtime.workspace, message.attachments)

    async def _hand_answer(
        self,
        handle: RunHandle,
        card: ApprovalRecord,
        asked: RunRecord,
        message: QueuedMessage,
        files: tuple[StoredAttachment, ...],
    ) -> None:
        """Give the run at work ``handle``, which takes the answers of ``asked`` (:meth:`_takes_answers_of`), the
        owner's answer ``message`` to ``card`` that waited in the queue, with its ``files``: as the answer to a question
        of ``asked`` (item 2280), or as Dot's words of a step kept for them (:meth:`_hand_kept`), each with what it does
        to trust when it is given to the run at work at once. Raises :class:`asyncio.QueueShutDown` when the run reads
        nothing more."""
        if card.severity == SECRET_SEVERITY and card.status == "approved":
            await self._hand_secret(handle, card, message.source)
        elif card.kept_until is not None:
            self._hand_kept(handle, card, message.text, message.source, await self._ended_tainted(asked.id))
        else:
            tainted: bool = await self._ended_tainted(asked.id)
            handle.inbox.put_nowait(_answer_input(card, asked, message.text, message.source, tainted, files))

    async def _hand_queued_answers(self, run: RunRecord, asked: RunRecord, started_by: str) -> None:
        """Hand the run ``run``, which a queued answer (``started_by``) to a card of the task of ``asked`` started, the
        other answers to its questions and kept steps that wait in its chat's queue (item 2280): each goes to it as its
        own answer, at its next step, instead of starting one more run of the same task after it. One the run can no
        longer read goes back to the queue."""
        store: Store = self._runtime.store
        handle: RunHandle | None = self._handles.get(run.id)
        if handle is None:
            return
        for message in await store.list_queued(run.thread_id):
            if message.id == started_by or message.answers is None:
                continue
            card: ApprovalRecord = await store.get_approval(message.answers)
            if (await self._asker_of(card)).id != asked.id:
                continue
            try:
                # The files first: an answer whose files cannot be read stays in the queue.
                files: tuple[StoredAttachment, ...] = await self._answer_files(message)
                taken: QueuedMessage = await store.take_queued(message.id)
            except (RunConflict, NotFoundError) as exc:
                # Started, edited or taken out by another hand meanwhile: it is not this run's to take.
                log.info("queued_answer_not_handed", run_id=run.id, message_id=message.id, error=exc.message)
                continue
            try:
                await self._hand_answer(handle, card, asked, taken, files)
            except asyncio.QueueShutDown:
                await store.put_back_queued(taken)
                return
            log.info("question_answered", approval_id=card.id, run_id=run.id, delivered="steer", message_id=taken.id)

    def _active_on(self, thread_id: str) -> RunHandle | None:
        """The run of this process that is active on ``thread_id``, if any."""
        return next((handle for handle in self._handles.values() if handle.thread_id == thread_id), None)

    async def _ledger_ids(self, thread_id: str) -> tuple[str, ...]:
        """The ledger ids the thread's newest continuity note kept, so a handoff after a compaction still names them."""
        messages = await self._runtime.store.load_messages(thread_id, 0)
        return identities_of([message.content for message in messages])

    async def _resumption(
        self, old: RunRecord, reason: HandOff, calls: tuple[InterruptedCall, ...], automatic: bool
    ) -> Resumption:
        """What a run that goes on from ``old`` is handed: the reason, the calls, the newest plan and the ids it named,
        from its ledger snapshot, or from its chat's newest compaction note when the snapshot cannot be read.
        The process groups ``recover`` ended for ``old`` ride along here and are forgotten as the run that goes
        on from it is registered (:meth:`_forget_stopped_groups`, item 3102) — a refused launch keeps them for
        the retry. Groups of a run nobody goes on from stay, but `recover` makes them only at a start, one lot
        per interrupted run."""
        plan: EventRecord | None = await self._runtime.store.last_event(old.id, PLAN_EVENT)
        state: LoopState | None = await load_loop_state(self._runtime.store, old.id)
        return Resumption(
            from_run_id=old.id,
            cut_off=reason,
            automatic=automatic,
            calls=calls,
            plan=EMPTY_PLAN if plan is None else plan_from_event(plan),
            identities=await self._ledger_ids(old.thread_id) if state is None else state.ledger.named,
            ladder="reset" if state is None else "restored",
            stopped=tuple(stopped_line(group) for group in self._stopped_groups.get(old.id, [])),
            proof=await run_checks(self._runtime.store, old.id),
            open_cards=await self._open_cards(old),
        )

    async def _open_cards(self, old: RunRecord) -> tuple[OpenCard, ...]:
        """The questions and secret cards that wait on the chat of ``old`` for its task (:meth:`_cards_of_task`)."""
        return tuple(
            [
                OpenCard(tool=card.tool, title=card.summary, sign_in=sign_in_card(card.args) is not None)
                for card in await self._cards_of_task(old)
            ]
        )

    async def _cards_of_task(self, old: RunRecord) -> list[ApprovalRecord]:
        """The open questions and secret cards of the task of ``old`` (item 4382): its own, and those of the runs it was
        resumed from or whose card's answer started it. Told by the link each keeps, not by the goal: two firings of a
        schedule, or two messages of the same words, are no one task."""
        store: Store = self._runtime.store
        task: set[str] = {old.id}
        origin: JsonValue = old.id
        while isinstance(origin, str) and len(task) <= RESUMES_FOLLOWED:
            resumed: EventRecord | None = await store.last_event(origin, RESUMED_EVENT)
            queued: EventRecord | None = await store.last_event(origin, "run_queued")
            origin = (None if resumed is None else resumed.data.get("from_run_id")) or (
                None if queued is None else queued.data.get(ANSWERS_RUN)
            )
            if isinstance(origin, str):
                task.add(origin)
        return [
            card
            for card in await store.left_questions(old.thread_id)
            if card.severity in QUESTION_SEVERITIES
            and card.args.get(HOP_CARD_KEY) is None  # the daemon's own question, never the run's
            and card.run_id in task
        ]

    async def _continuation(self, thread_id: str) -> tuple[str, Resumption | None, str] | None:
        """The note for the next run of ``thread_id`` when its newest run was blocked, failed, cut off or stopped by
        the owner, in front of the owner's message, and what the run takes over from that run. A run that was blocked,
        failed or cut off hands on its plan and its ledger (the owner is continuing it). One the owner stopped hands on
        nothing but the note (item 2278, :func:`dotagent.agent.resume.after_stop_note`): their message may go on with
        it, ask about it or ask for something else, and the note says what each means. ``None`` when that run ended
        done or is a scheduled run: that keeps the path it already has."""
        newest: list[RunRecord] = await self._runtime.store.list_runs(1, thread_id)
        if not newest:
            return None
        old: RunRecord = newest[0]
        # A scheduled firing is resumed by hand when it was cut off. The next message in its chat is not given a
        # second note: the schedule's own session already carries the goal.
        reason: HandOff | None = None if old.source == SCHEDULE_SOURCE else handoff_of(old)
        if reason is None:
            return None
        if reason == "stopped":
            return await self._stopped_note(old), None, old.id
        resumption: Resumption = await self._resumption(
            old, "continued", await interrupted_calls_now(self._runtime, old), False
        )
        return resume_note(old.goal, resumption), resumption, old.id

    async def _stopped_note(self, old: RunRecord) -> str:
        """The note in front of the owner's next message for ``old``, a run they stopped: how many steps it took and
        how the calls it was in ended (:func:`dotagent.agent.resume.after_stop_note`), in Dot's own words
        alone."""
        return after_stop_note(old.steps, await interrupted_calls_now(self._runtime, old))

    async def _said_after_end(
        self, thread_id: str | None, source: str, parent_run_id: str | None
    ) -> tuple[str, TakenPlan | None, str] | None:
        """The note in front of a message of the owner's that starts a run in a chat whose newest run was blocked,
        failed, cut off or stopped by them (items 2278 and 4063), and the plan the run takes from that run: its own,
        when it has open steps and the run was not stopped. ``None`` for any other start: a new chat, a run another run
        starts, a schedule's, a watcher's, a code review's or an eval's, a message a channel starts a run with, a chat
        whose newest run ended done, and one whose newest run is a schedule's firing that was cut off, which the
        schedule's own session carries. A message from the queue has the note of :meth:`_continuation` instead."""
        if thread_id is None or parent_run_id is not None or source not in _SAID_SOURCES:
            return None
        newest: list[RunRecord] = await self._runtime.store.list_runs(1, thread_id)
        if not newest:
            return None
        old: RunRecord = newest[0]
        reason: HandOff | None = None if old.source == SCHEDULE_SOURCE else handoff_of(old)
        if reason is None:
            return None
        if reason == "stopped":
            return await self._stopped_note(old), None, old.id
        calls: tuple[InterruptedCall, ...] = await interrupted_calls_now(self._runtime, old)
        event: EventRecord | None = await self._runtime.store.last_event(old.id, PLAN_EVENT)
        plan: PlanPayload = EMPTY_PLAN if event is None else plan_from_event(event)
        # Its steps alone: the targets of the old task would be what the goal check holds an answer to another one to.
        steps: PlanPayload = plan.model_copy(update={"targets": ""})
        taken: TakenPlan | None = TakenPlan(from_run_id=old.id, plan=steps) if open_steps(plan.steps) else None
        stopped: int = len(self._stopped_groups.get(old.id, []))
        return after_end_note(reason, old.steps, calls, taken is not None, stopped), taken, old.id

    async def _resume(self, old: RunRecord, calls: tuple[InterruptedCall, ...], automatic: bool) -> RunRecord:
        """:meth:`_go_on` on the chat's model when the owner picked another one since the run started (item 2071),
        refused at once when its provider cannot answer, as a message on it would be; else on the run's own."""
        store: Store = self._runtime.store
        chosen: ResumeChoices = resume_choices(
            old.model,
            old.effort,
            old.speed,
            await store.chat_choices(old.thread_id),
            picked_over(await store.last_event(old.id, "run_queued")),
        )
        if chosen.model != old.model:
            await self.check_model_answers(parse_model_ref(chosen.model))
            if chosen.effort is not None and not await self._level_offered(chosen.model, chosen.effort):
                chosen = chosen.model_copy(update={"effort": None})
            log.info("run_resumed_on_the_chats_model", run_id=old.id, model=chosen.model, was=old.model)
        return await self._go_on(old, calls, automatic, chosen)

    async def _default_approvals(self, thread_id: str) -> ApprovalMode:
        """The approval mode a message starts with in a chat set to the default: the mode of the agent whose chat it is,
        when that has one (:func:`agent_bounds`), else the configured one."""
        agent_id: str | None = (await self._runtime.store.get_thread(thread_id)).agent_id
        own: ApprovalMode | None = (
            None if agent_id is None else (await self._runtime.store.get_agent(agent_id)).approvals
        )
        return self._runtime.config.policy.approvals if own is None else own

    async def _chat_approvals(self, chat_id: str) -> ApprovalMode:
        """The approval mode in force in the chat ``chat_id``, whose mode the owner sets (item 4209): the one it keeps,
        else what the default means there."""
        kept: ChatChoices | None = await self._runtime.store.chat_choices(chat_id)
        if kept is None or kept.approvals is None:
            return await self._default_approvals(chat_id)
        return kept.approvals

    async def _go_on(
        self, old: RunRecord, calls: tuple[InterruptedCall, ...], automatic: bool, chosen: ResumeChoices
    ) -> RunRecord:
        """Launch the run that resumes ``old`` on its thread, as ``chosen``, with its settings and its newest plan: its
        first message is the note of :func:`dotagent.agent.resume.resume_note`. Its approvals are the run's, or the
        chat's where a stricter mode is in force there since (items 4155 and 4209). ``automatic`` is recorded in the
        ``resumed`` event. A run of one of the owner's agents goes on as that agent, within its bounds (item 462);
        deleting an agent clears the runs' ``agent_id``, so the one kept here is an agent that is there."""
        reason: HandOff | None = handoff_of(old)
        if reason is None:
            raise RunConflict("this run cannot be resumed", {"run_id": old.id, "status": old.status})
        resumption: Resumption = await self._resumption(old, reason, calls, automatic)
        picked: ApprovalMode | None = approvals_since(
            await self._runtime.store.last_event(old.id, "run_queued"),
            await self._runtime.store.chat_choices(old.thread_id),
            await self._chat_approvals(await self._chat_of(old.thread_id)),
        )
        cut_off: HandOff = reason
        run, _ = await self._launch(
            old.goal,
            old.mode,
            chosen.model,
            old.thread_id,
            RESUME_SOURCE,
            None,
            chosen.effort,
            chosen.speed,
            old.approvals if picked is None else stricter_approvals(old.approvals, picked),
            old.goal_mode,
            RunOpening(
                text=resume_note(old.goal, resumption),
                files=(),
                resumed=resumption,
                once=old.once,
                carried=(),
                picks=NO_PICKS,
                owner_words=(),
                # A restart does not begin a chain: the run it goes on from is as far from its start as it was.
                hops=old.hops,
                from_run_id=old.id,
                handed_from=old.id,
                goes_on=True,
            ),
            old.agent_id,
        )
        log.info("run_resumed", run_id=run.id, from_run_id=old.id, cut_off=cut_off, automatic=automatic)
        return run

    async def _unattended(self, thread_id: str, run_id: str, origin: str | None, opener: str | None) -> bool:
        """Whether the run ``run_id`` of the chat ``thread_id``, whose chain began with a run of the source ``origin``
        (:meth:`_origin`), is one nobody started (item 2016): by that origin and its chat's opener
        (:func:`unattended_origin`), and, for a run that goes on in a chat without the owner's message
        (:data:`_CARRIED_SOURCES`), by the chat's runs before it too: a schedule's firing in the owner's chat
        (``/loop``) leaves a command in the background, and the run that tells its end goes on from that firing (the
        security review of item 2016)."""
        if unattended_origin(origin, opener):
            return True
        return origin in _CARRIED_SOURCES and await self._carried_unattended(thread_id, run_id)

    async def _works_unattended(self, run: RunRecord) -> bool:
        """Whether the work of the stored run ``run`` is work nobody started (item 4040): the run at the top of its
        delegations is marked so, or is one by its origin (:meth:`_unattended`). So is one whose top is gone."""
        top: RunRecord | None = await self._top_of(run)
        if top is None or await self._marked_unattended(top.id):
            return True
        opener: str | None = await self._runtime.store.opened_by(top.thread_id)
        return await self._unattended(top.thread_id, top.id, await origin_source(self._runtime, top), opener)

    async def _goes_on_unattended(self, ended_parent: RunRecord | None, opening: RunOpening) -> bool:
        """Whether a run goes on from one marked as work nobody started (:meth:`_marked_unattended`): the run at the top
        of a resumed helper's ended parent, or the run it resumes or was handed on from (``opening.from_run_id``)."""
        if ended_parent is not None:
            top: RunRecord | None = await self._top_of(ended_parent)
            return top is None or await self._marked_unattended(top.id)
        return opening.from_run_id is not None and await self._marked_unattended(opening.from_run_id)

    async def _marked_unattended(self, run_id: str) -> bool:
        """Whether the run ``run_id`` went on with work nobody started, though its source and its chat do not say so
        (item 4040): it left :data:`UNATTENDED_EVENT` when it started."""
        return bool(await self._runtime.store.events_of_kind(run_id, UNATTENDED_EVENT, 1))

    async def _spoken(self, thread_id: str, run_id: str, origin: str) -> bool:
        """Whether the run ``run_id`` of the chat ``thread_id``, whose chain began with a run of the source ``origin``,
        carries on a task started by voice (item 2652): a run of the source ``voice``, or one that goes on in the chat
        without the owner's message (:data:`_CARRIED_SOURCES`: the end of a command in the background, a helper's
        report, a work order) from such a run, the newest of the chat's earlier runs that is not itself carried (the
        security review of item 2652: a mail a spoken task put off until its command ended went out with no tap)."""
        if origin == VOICE_SOURCE:
            return True
        if origin not in _CARRIED_SOURCES:
            return False
        for earlier in await self._runtime.store.list_runs(_CARRIED_RUNS_READ, thread_id):
            if earlier.id == run_id:
                continue
            if await self._marked_spoken(earlier.id):
                return True
            earlier_origin: str | None = await origin_source(self._runtime, earlier)
            if earlier_origin not in _CARRIED_SOURCES:
                return earlier_origin == VOICE_SOURCE
        return False

    async def _goes_on_spoken(self, ended_parent: RunRecord | None, opening: RunOpening) -> bool:
        """Whether a run goes on from one that asked as a run started by voice (item 2652): the ended parent of a
        resumed helper, or the run it resumes or was handed on from (``opening.from_run_id``), marked so
        (:meth:`_marked_spoken`)."""
        if ended_parent is not None and await self._marked_spoken(ended_parent.id):
            return True
        return opening.from_run_id is not None and await self._marked_spoken(opening.from_run_id)

    async def _marked_spoken(self, run_id: str) -> bool:
        """Whether the run ``run_id`` asked as a run started by voice (item 2652): it left :data:`SPOKEN_EVENT`, as
        every such run does when it starts and a run a spoken request was steered into does then."""
        return bool(await self._runtime.store.events_of_kind(run_id, SPOKEN_EVENT, 1))

    async def _steered_by_voice(self, handle: RunHandle) -> None:
        """Make the run at work ``handle``, which a spoken request is steered into, and its helpers at work ask as runs
        started by voice from their next step (item 2652: the queue's Steer on a spoken request did not), and keep the
        mark with the run (:data:`SPOKEN_EVENT`) for the runs that resume it or carry it on. A helper it delegates later
        takes its gate's."""
        family: set[str] = {handle.run_id}
        grown: bool = True
        while grown:
            below: set[str] = {
                other.run_id for other in self._handles.values() if other.parent_run_id in family
            } - family
            family |= below
            grown = bool(below)
        for run_id in family:
            marked: RunHandle | None = self._handles.get(run_id)
            if marked is not None and not marked.gate.spoken:
                marked.gate.spoken = True
                await self._runtime.bus.emit(run_id, SPOKEN_EVENT, {"steered": True}, True)

    async def _keep_start_marks(self, run_id: str, spoken: bool, unattended: bool, wait_noted: bool) -> None:
        """Keep with a run that starts what its end, and the runs that resume it or carry it on, read of its start:
        that it asks as a run started by voice (:meth:`_marked_spoken`), that it goes on with work nobody started
        (:meth:`_marked_unattended`), and that it is a firing under the note of a wait on the owner."""
        if unattended:
            await self._runtime.bus.emit(run_id, UNATTENDED_EVENT, {}, True)
        if spoken:
            await self._runtime.bus.emit(run_id, SPOKEN_EVENT, {}, True)
        if wait_noted:
            await self._runtime.bus.emit(run_id, OWNER_WAIT_NOTED_EVENT, {}, True)

    async def _carried_unattended(self, thread_id: str, run_id: str) -> bool:
        """Whether a run that goes on in the chat ``thread_id`` without the owner's message goes on from a run nobody
        started: the newest of the chat's earlier runs that is not itself such a run is one, followed back through
        resumes. Unattended when none of the newest :data:`_CARRIED_RUNS_READ` tells, as an origin that cannot be read
        is."""
        for earlier in await self._runtime.store.list_runs(_CARRIED_RUNS_READ, thread_id):
            if earlier.id == run_id:
                continue
            if await self._marked_unattended(earlier.id):
                return True
            origin: str | None = await origin_source(self._runtime, earlier)
            if origin not in _CARRIED_SOURCES:
                return origin is None or origin in _NOBODY_STARTED
        return True

    async def _origin(self, source: str, ended_parent: RunRecord | None, opening: RunOpening) -> str | None:
        """The source the chain of a run of ``source`` began with (item 2016): for a resumed helper whose parent ended
        (``ended_parent``), the source of the run at the top of its delegations, followed back through its resumes (a
        helper's own source, ``delegate`` or ``team``, says nothing of who started the work: the pre-push review); for
        a run that resumes another, the resumed run's (``opening.from_run_id``), followed back the same way; else its
        own. ``None`` when it cannot be read."""
        if ended_parent is not None:
            top: RunRecord | None = await self._top_of(ended_parent)
            return None if top is None else await origin_source(self._runtime, top)
        if source != RESUME_SOURCE:
            return source
        if opening.from_run_id is None:
            return None
        return await stored_origin_source(self._runtime, opening.from_run_id)

    async def _dot_origin(self, ended_parent: RunRecord | None, opening: RunOpening) -> str | None:
        """The source the marks of a run Dot resumes on its own are read from (item 2027): for a helper whose parent
        ended (``ended_parent``), the run at the top of its delegations; for a run the daemon resumed, the run it
        resumes (``opening.from_run_id``); each followed back through the resumes the daemon made, up to one the
        owner made by hand (:func:`dotagent.agent.resume.origin_short_of_the_owner`). ``None`` when it cannot be
        read."""
        if ended_parent is not None:
            top: RunRecord | None = await self._top_of(ended_parent)
            return None if top is None else await origin_short_of_the_owner(self._runtime, top)
        if opening.from_run_id is None:
            return None
        try:
            resumed: RunRecord = await self._runtime.store.get_run(opening.from_run_id)
        except NotFoundError:
            return None
        return await origin_short_of_the_owner(self._runtime, resumed)

    async def _top_of(self, run: RunRecord) -> RunRecord | None:
        """The run at the top of ``run``'s delegations: ``run`` itself when no run delegated it. ``None`` when a run of
        the chain is gone, or the chain is longer than :data:`dotagent.agent.resume.RESUMES_FOLLOWED`."""
        for _ in range(RESUMES_FOLLOWED):
            if run.parent_run_id is None:
                return run
            try:
                run = await self._runtime.store.get_run(run.parent_run_id)
            except NotFoundError:
                return None
        return None

    async def _hops_among(self, run_ids: Sequence[str]) -> int:
        """The most hops of the runs ``run_ids``: how far from the start of its chain a run that reads them is (item
        1741)."""
        hops: int = 0
        for run_id in dict.fromkeys(run_ids):
            hops = max(hops, (await self._runtime.store.get_run(run_id)).hops)
        return hops

    async def _hands_off_unasked(self, opening: RunOpening) -> bool:
        """Whether the run the hand-off comes from is a yolo one, or free mode is on: a hand-off such a run makes is
        refused nothing, whatever mode the run it starts asks in (an agent set to ask, item 1741)."""
        if self._runtime.approvals.free:
            return True
        if opening.from_run_id is None:
            return False
        try:
            return (await self._runtime.store.get_run(opening.from_run_id)).approvals == "yolo"
        except NotFoundError:
            return False

    async def _tell_of_the_hop_limit(self, opening: RunOpening, goal: str) -> None:
        """What a yolo run's hand-off, or any run's while free mode is on, does past ``[agent] max_hops`` (item 1741):
        it is made all the same, logged, and the owner is told once, at the first hand-off past the limit, with the
        run it came from to open and stop. Nothing is refused and nothing waits: no question goes through the
        approval broker."""
        limit: int = self._runtime.config.agent.max_hops
        if not over_the_hop_limit(opening.hops, limit):
            return
        log.warning(
            "hop_limit_passed",
            hops=opening.hops,
            limit=limit,
            from_run_id=opening.from_run_id,
            goal=truncate_tail(" ".join(goal.split()), _HOP_GOAL_CHARS),
        )
        told_of: str = "" if opening.from_run_id is None else opening.from_run_id
        if opening.hops != limit + 1 or told_of in self._hop_told:
            return
        self._hop_told.add(told_of)
        route: str = "#/" if opening.from_run_id is None else f"#/runs/{opening.from_run_id}"
        await tell_owner(
            self._runtime.bus,
            "Agents are handing work to each other",
            f"{limit} hand-offs in a row since a message of yours, and they go on (yolo and free mode refuse nothing). "
            "Open the run to see it, and stop it there if it is a loop.",
            route,
            "system",
            "",
        )

    async def _keep_to_the_hop_limit(self, opening: RunOpening, goal: str) -> None:
        """Refuse the run when it is more hand-offs from a message of a person, a schedule or a watcher than ``[agent]
        max_hops`` allows (item 1741, the stop of an agent-to-agent loop that no run can reset: ``opening.hops`` is
        set here by the manager from the run the hand-off came from). It is logged, the run it came from gets a card
        for the owner, and :class:`HopLimitReached` goes to the caller, which does not make the hand-off. 0: no
        limit. Only for a run that is not a yolo one, while free mode is off (:meth:`_tell_of_the_hop_limit` is the
        other)."""
        limit: int = self._runtime.config.agent.max_hops
        if not over_the_hop_limit(opening.hops, limit):
            return
        log.warning(
            "hop_limit_reached",
            hops=opening.hops,
            limit=limit,
            from_run_id=opening.from_run_id,
            goal=truncate_tail(" ".join(goal.split()), _HOP_GOAL_CHARS),
        )
        if opening.from_run_id is not None:
            await self._leave_hop_card(opening.from_run_id, opening.hops, limit)
        raise HopLimitReached(
            f"this would be hand-off number {opening.hops} from agent to agent in a row since the last message of a "
            f"person, and {limit} are allowed: it was not made, and the owner has a card to let the work go on or to "
            "stop it. Do not try it again; say in your answer that the chain stopped here",
            {"hops": opening.hops, "limit": limit, "from_run_id": opening.from_run_id},
        )

    async def _leave_hop_card(self, run_id: str, hops: int, limit: int) -> None:
        """Leave the owner the question of a chain the limit stopped, on the run it came from, once for as long as one
        stands there: "Allow once" is their answer, which goes to the run as their message and so begins a chain of its
        own, and "Stop" lets it end."""
        store: Store = self._runtime.store
        for left in await store.list_left_questions(run_id):
            if left.args.get(HOP_CARD_KEY) is not None:
                return
        question: str = (
            f"The agents have handed work to each other {hops - 1} times in a row without a message of yours (the "
            f"limit is {limit}). Let it go on?"
        )
        details: JsonObject = {
            "question": question,
            "options": [
                {
                    "label": HOP_CARD_ALLOW,
                    "description": "Let the work go on; the count starts again.",
                    "recommended": False,
                },
                {"label": HOP_CARD_STOP, "description": "Leave it where it stopped.", "recommended": False},
            ],
            "multiple": False,
            HOP_CARD_KEY: hops,
        }
        card: ApprovalRecord = await self._runtime.approvals.leave(run_id, ASK_USER_TOOL, question, "question", details)
        if card.status != "left":
            # A code review's, denied at once (item 2761): nobody is told.
            return
        try:
            await self._runtime.notify("Dot has a question", question)
        except Exception as error:  # noqa: BLE001 - a notification that fails must not fail the stop
            log.warning("hop_card_notify_failed", run_id=run_id, error=str(error))

    async def _launch(
        self,
        goal: str,
        mode: RunMode,
        model: str | None,
        thread_id: str | None,
        source: str,
        parent_run_id: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        opening: RunOpening,
        agent_id: str | None,
        team_id: str | None = None,
        *,
        sent_claim: SentClaim | None = None,
    ) -> tuple[RunRecord, RunHandle]:
        """Create the run, register it and start its task (:meth:`_launch_run`), unless a stop since the start entered
        holds it (:class:`StartStopped`, item 3722)."""
        entered: StopMarks = self._entered_marks()
        # Here before a new chat is made for it; its thread's own stops are read where the run is stored.
        self._refuse_stopped_start(entered, (), thread_id)
        under_way: asyncio.Event = asyncio.Event()
        self._launches.add(under_way)
        try:
            async with self._overtaking_plan_resumes(thread_id, source):
                return await self._launch_run(
                    goal,
                    mode,
                    model,
                    thread_id,
                    source,
                    parent_run_id,
                    effort,
                    speed,
                    approvals,
                    goal_mode,
                    opening,
                    agent_id,
                    team_id,
                    entered,
                    sent_claim=sent_claim,
                )
        finally:
            self._launches.discard(under_way)
            under_way.set()

    async def _launch_run(
        self,
        goal: str,
        mode: RunMode,
        model: str | None,
        thread_id: str | None,
        source: str,
        parent_run_id: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        opening: RunOpening,
        agent_id: str | None,
        team_id: str | None,
        entered: StopMarks,
        *,
        sent_claim: SentClaim | None = None,
    ) -> tuple[RunRecord, RunHandle]:
        """Create the run, register it and start its task. A run launched by an active, untrusted parent is untrusted;
        ``team_id`` makes the new chat it opens (``thread_id``
        ``None``) a chat with that team (item 610)."""
        runtime: Runtime = self._runtime
        implicit_agent: bool = False
        if agent_id is None and thread_id is not None:
            # A chat that is an agent's own answers as that agent to every message that reaches it, whichever path it
            # came by: the pages, the chat list, the phone, a reaction, a queue that drains, a background command that
            # ends. It is its agent's from the start, so the agent's reasoning level and approvals are the ones
            # the run is checked and started with, as :meth:`start_for_agent` does for a page's message.
            agent_id = (await runtime.store.get_thread(thread_id)).agent_id
            if agent_id is not None:
                bounds: AgentBounds = agent_bounds(await runtime.store.get_agent(agent_id), model, effort, approvals)
                model, effort, approvals = bounds.model, bounds.effort, bounds.approvals
                implicit_agent = True
        model_ref: str = model if model is not None else self.main_model()
        runs_on: ModelRef = parse_model_ref(model_ref)
        # A command run asks no model (item 2323): there is none to check.
        if implicit_agent and runs_on.provider != COMMAND_PROVIDER:
            await self.check_model_answers(runs_on)
        level: Effort = runtime.config.models.effort if effort is None else effort
        approval_mode: ApprovalMode = runtime.config.policy.approvals if approvals is None else approvals
        if approval_mode == "yolo" or await self._hands_off_unasked(opening):
            # A yolo run, whether it hands off or is handed to, and every run while free mode is on are refused nothing
            # new (docs/freedom.md): past the limit the hand-off is made, and the owner is told once (item 1741).
            await self._tell_of_the_hop_limit(opening, goal)
        else:
            await self._keep_to_the_hop_limit(opening, goal)
        if goal_mode is True and mode == "chat":
            raise ConfigError("goal mode is for task and research runs, not for a chat", {"mode": mode})
        await self._check_picks(opening.picks, mode, runs_on, agent_id, approval_mode, source)
        # A chat has no finish to check.
        with_goal_mode: bool = mode != "chat" and (runtime.config.agent.goal_mode if goal_mode is None else goal_mode)
        if thread_id is None:
            thread: ThreadRecord = await runtime.store.create_thread(thread_title(goal), source, team_id)
            return await self._register_run(
                goal,
                mode,
                model_ref,
                thread.id,
                source,
                parent_run_id,
                level,
                speed,
                approval_mode,
                with_goal_mode,
                opening,
                agent_id,
                entered,
                sent_claim=sent_claim,
            )
        self._claim_thread(thread_id)
        try:
            await runtime.store.get_thread(thread_id)
            if opening.resumed is not None:
                # Checked again under the claim: a run that started on the thread since, such as another resume of the
                # same run, went on from it already.
                await self._require_newest(thread_id, opening.resumed.from_run_id)
            return await self._register_run(
                goal,
                mode,
                model_ref,
                thread_id,
                source,
                parent_run_id,
                level,
                speed,
                approval_mode,
                with_goal_mode,
                opening,
                agent_id,
                entered,
                sent_claim=sent_claim,
            )
        finally:
            self._claimed.discard(thread_id)

    async def _check_picks(
        self,
        picks: RunPicks,
        mode: RunMode,
        model: ModelRef,
        agent_id: str | None,
        approvals: ApprovalMode,
        source: str,
    ) -> None:
        """Refuse ``picks`` (item 318) that a run of ``mode`` on ``model`` for ``agent_id`` (``None`` for Dot) with
        ``approvals``, sent from ``source``, could not start with (:func:`picks_problems`): the tools it may use are its
        mode's, within the agent's bounds, which take in the servers the owner picked (item 415), as the loop gives
        them. A run on one of OpenCode's models goes whole to OpenCode's own agent (item 283), whose first message is
        the owner's words alone, so it takes no picks; one on the Claude plan takes the skills, the servers and the
        accounts, which Dot gives it (items 1022 and 1063: the door has the mail and calendars), but not Plan first,
        whose plan and ask are Dot's own loop's."""
        if picks == NO_PICKS:
            return
        whole: str | None = WHOLE_RUN_AGENTS.get(model.provider)
        if model.provider == CLAUDE_CODE_PROVIDER and picks.plan_first:
            # Claude Code takes the picked skills and accounts in its first message and the picked servers' and the
            # accounts' tools through Dot's door (items 1022 and 1063); the plan of Plan first is Dot's loop's, which it
            # does not run.
            raise InvalidValueError(
                f"the message cannot start with what was picked for it: {model.label} works as Claude Code, "
                "which takes skills, connected apps and accounts but not Plan first; send it without it, or on one "
                "of Dot's own models",
                {"model": model.label, "plan_first": picks.plan_first},
            )
        if whole is not None and model.provider != CLAUDE_CODE_PROVIDER:
            raise InvalidValueError(
                f"the message cannot start with what was picked for it: {model.label} works as {whole}, "
                "which takes no plugins, skills or Plan first; send it without them, or on one of Dot's own models",
                {
                    "model": model.label,
                    "plugins": list(picks.plugins),
                    "skills": list(picks.skills),
                    "plan_first": picks.plan_first,
                },
            )
        runtime: Runtime = self._runtime
        names: list[str] = [tool.spec.name for tool in tools_for_mode(runtime.registry, mode)]
        agent: AgentRecord | None = None if agent_id is None else await runtime.store.get_agent(agent_id)
        bounds: frozenset[str] | None = bounded_tools(agent)
        if bounds is not None:
            picked: frozenset[str] = picked_groups(picks)
            names = [name for name in names if name in bounds or group_of(name) in picked]
        catalog: SkillCatalog = await asyncio.to_thread(
            load_skills, runtime.config.skills, runtime.plugins.plugins, playbooks_dir()
        )
        offered: tuple[Skill, ...] = await offered_to_run(runtime.config, catalog, agent_id)
        # A server still connecting after the daemon's start counts as connected, so that the message is taken; its
        # run judges the picks again once the servers stand (item 4260).
        starting: tuple[str, ...] = runtime.mcp.starting()
        problems: list[str] = picks_problems(
            picks,
            mode,
            frozenset(groups_of(names)) | frozenset(plugin_group(server) for server in starting),
            (*runtime.mcp.connected(), *starting),
            [account.address for account in await runtime.accounts.accounts()],
            [skill.name for skill in offered],
            can_ask_user(source, None, approvals),
        )
        if problems:
            raise InvalidValueError(
                f"the message cannot start with what was picked for it: {'; '.join(problems)}",
                {
                    "plugins": list(picks.plugins),
                    "skills": list(picks.skills),
                    "accounts": list(picks.accounts),
                    "plan_first": picks.plan_first,
                },
            )

    def _owner_id(self) -> str:
        """The owner of this process's runs, taken with the first of them; nothing awaits between the check and the
        take, so two runs that start at once share it."""
        if self._owner is None:
            self._owner = RunOwner(run_owners_dir())
        return self._owner.id

    def _claim_thread(self, thread_id: str) -> None:
        """Reserve a thread for a run that is about to be registered. The check and the claim have no await between
        them, so two sends to one thread cannot both pass: the second meets the claim of the first, or its handle."""
        if thread_id in self._claimed or any(handle.thread_id == thread_id for handle in self._handles.values()):
            raise RunConflict("a run is already active on this thread", {"thread_id": thread_id})
        if self._ending_on(thread_id):
            raise RunConflict(
                "the last run of this thread has ended, and its end is stored as soon as the database takes it: try "
                "again in a moment",
                {"thread_id": thread_id},
            )
        self._claimed.add(thread_id)

    def _ending_on(self, thread_id: str) -> bool:
        """Whether a run of ``thread_id`` has ended in this process but is still at work in the store, its end refused
        and waiting to be stored (:meth:`store_left_ends`): a run started beside it would work on the chat with it, and
        its late end would move the chat's queue as if it had just ended (item 553)."""
        return any(left.run.thread_id == thread_id for left in self._left_ends.values())

    async def _starts_tainted(self, parent: RunHandle | None, thread_id: str, source: str, opening: RunOpening) -> bool:
        """Whether a run starts tainted, as the run it goes on from is (item 243): a delegated run as its parent is now,
        a resumed run as the run it resumes was when it was cut off, and the run that tells its chat of a command in the
        background as the chat's last run ended, since that message is Dot's and only a message of the owner restores
        trust. A run that goes on from the runs it names (``opening.carried``) starts tainted when any of them ended so,
        for the same reason: a schedule's firing, from the earlier runs whose words it reads (item 257); the run a kept
        step's answer starts, from the run that kept it, the run at the top of its delegations and the chat's last run
        (items 482, 485); and the run the answer to a question of a run the owner watched starts, from the run that
        asked and the chat's last run (item 508). The run a watcher starts (``opening.tainted``, item 571) starts
        tainted whatever it goes on from: a third party's words set it off. Any other run starts untainted. Asked
        before the run's record is made: the chat's last run is the one before it."""
        if opening.tainted or source in UNTRUSTED_REPLAY_SOURCES:
            return True
        # A chat may hold the words of a run deleted since with the chat that sent it its work (item 952): the chat kept
        # that run's mark, which binds every run there until a message of the owner's own clears it, the work that goes
        # on there, a kept step's answer, a reaction's follow-up, a resume and the notice of a command in the
        # background among them (the pre-push reviews of item 955).
        if not _owners_message(parent, source, opening) and await self._runtime.store.thread_tainted(thread_id):
            return True
        if parent is not None and parent.gate.tainted:
            return True
        # The run it resumes is one thing it goes on from; the owner's message after a run that failed goes on from it
        # with the skills picked for the message, which are in its first message all the same (item 2521). The run whose
        # plan it takes (item 4063) is another: the plan is that run's words.
        earlier_id: str | None = (
            opening.taken_plan.from_run_id
            if opening.taken_plan is not None
            else opening.resumed.from_run_id
            if parent is None and opening.resumed is not None
            else None
        )
        if earlier_id is not None:
            if await self._ended_tainted(earlier_id):
                return True
            # The handoff puts the earlier goal in front of the new message. A removed post start's words do not become
            # the owner's, even if an older Dot did not mark them. An origin pruned away is judged by the taint kept for
            # the run before pruning (_ended_tainted above), so the owner's own chain stays clean.
            if await stored_origin_source(self._runtime, earlier_id) in UNTRUSTED_REPLAY_SOURCES:
                return True
        if parent is None and source == BACKGROUND_SOURCE:
            # A chat that a rewind emptied cannot say how its last run ended: its notice starts tainted.
            newest_run_id: str | None = await self._newest_run_id(thread_id)
            return newest_run_id is None or await self._ended_tainted(newest_run_id)
        for run_id in opening.carried:
            if await self._ended_tainted(run_id):
                return True
        return await self._picked_third_party_skill(opening.picks.skills)

    async def _keep_taken_plan(self, run_id: str, opening: RunOpening) -> None:
        """Make the plan the run takes (item 4063) its own, whichever program works it."""
        if opening.taken_plan is not None:
            await self._runtime.bus.emit(run_id, PLAN_EVENT, plan_event_data(opening.taken_plan.plan), True)

    async def _picked_third_party_skill(self, names: Sequence[str]) -> bool:
        """Whether one of the skills the owner picked for a message is a learned one whose record says it may carry
        content third parties can author (item 585): the run starts with its instructions in its first message, so it
        starts tainted, as a run that reads such a skill with the ``skill`` tool is."""
        if not names:
            return False
        entries: tuple[PlaybookEntry, ...] = await asyncio.to_thread(list_playbooks, playbooks_dir())
        return any(
            entry.meta.name in names and entry.meta.tainted is not False for entry in entries if not entry.retired
        )

    async def ended_tainted(self, run_id: str) -> bool:
        """Whether the run ``run_id`` ended having read content third parties can author (:meth:`_ended_tainted`)."""
        return await self._ended_tainted(run_id)

    async def _ended_tainted(self, run_id: str) -> bool:
        """Whether the run ``run_id`` was tainted when it ended, from its events (:func:`tainted_after`), or, when
        ``dotx prune`` deleted them, from what it recorded of them first (item 556)."""
        store: Store = self._runtime.store
        found: list[EventRecord] = [
            event for kind in TAINT_EVENTS if (event := await store.last_event(run_id, kind)) is not None
        ]
        return tainted_after(found) if found else await store.pruned_run_tainted(run_id)

    async def _register_run(
        self,
        goal: str,
        mode: RunMode,
        model_ref: str,
        thread_id: str,
        source: str,
        parent_run_id: str | None,
        level: Effort,
        speed: Speed,
        approval_mode: ApprovalMode,
        with_goal_mode: bool,
        opening: RunOpening,
        agent_id: str | None,
        entered: StopMarks,
        *,
        sent_claim: SentClaim | None = None,
    ) -> tuple[RunRecord, RunHandle]:
        """Create the run record and its gate, start its task and register its handle. The run asks for ``level``, or
        for the level of its choice for one message (item 251); its chat keeps ``level``."""
        runtime: Runtime = self._runtime
        asked_level: Effort = level if opening.once is None else ONE_MESSAGE_LEVELS[opening.once]
        parent: RunHandle | None = None if parent_run_id is None else self._handles.get(parent_run_id)
        # The run that delegated a helper a restart cut off, which the next start resumes after that run ended (item
        # 1668, :meth:`_resume_helper`): the helper's gate takes what that run's had, read again from its record.
        ended_parent: RunRecord | None = None
        if parent_run_id is not None and parent is None:
            # A helper takes its parent's taint, guards and where it keeps its steps from the parent's gate: one whose
            # parent has ended meanwhile would start with none of them (item 941), so it does not start.
            parent_record: RunRecord = await runtime.store.get_run(parent_run_id)
            # One whose end the store refused is ended too, though stored as at work (``_left_ends``, the review).
            if parent_record.status not in WORKING_STATUSES or parent_run_id in self._left_ends:
                if opening.resumed is None:
                    raise RunConflict(
                        "the run that delegated it has ended",
                        {"parent_run_id": parent_run_id, "status": parent_record.status},
                    )
                ended_parent = parent_record
        # What the run's start carries of the owner's words, as the way it started says (item 2611); a run of Dot's
        # words carries none, and one that says it does is a mistake of the code that started it.
        own: tuple[OwnerWord, ...] = lasting(opening.owner_words)
        if own and source in _NOT_THE_OWNERS_WORDS:
            raise InvalidValueError(
                "a run of Dot's own words carries no words of the owner", {"source": source, "words": len(own)}
            )
        instructions: tuple[OwnerWord, ...] = (
            await self._instructions_before(ended_parent)
            if ended_parent is not None
            else await self._instructions_for(own, thread_id, parent_run_id, parent)
        )
        starts_tainted: bool = await self._starts_tainted(parent, thread_id, source, opening)

        async def stored() -> RunRecord:
            return await runtime.store.create_run(
                thread_id,
                goal,
                mode,
                model_ref,
                parent_run_id,
                source,
                asked_level,
                speed,
                opening.once,
                approval_mode,
                with_goal_mode,
                agent_id,
                self._owner_id(),
                opening.follows,
                opening.hops,
                sent_claim=sent_claim,
                owner_words=own,
                goes_on=opening.goes_on,
            )

        scope: tuple[str, ...] = await self._stop_scope(thread_id)
        await self._refuse_dropped_resume(opening.resumed)
        self._refuse_stopped_start(entered, scope, thread_id)
        run: RunRecord = await self._stored_run(stored)
        # Before registration the launcher, not a worker, must end a failed or cancelled run.
        registered: bool = False
        launched: asyncio.Event = asyncio.Event()
        self._launching[run.id] = _Launching(thread_id, launched)
        try:
            chats: ChatChoices | None = None
            if parent_run_id is None and parse_model_ref(model_ref).provider != COMMAND_PROVIDER:
                # What the chat's next follow-up starts with, from its first run on (item 199): a move of the run
                # to a standby model later leaves it as it is. A command run's are none (item 2323): the owner's
                # message in its chat starts a run of a model.
                await runtime.store.keep_first_chat_choices(
                    thread_id,
                    ChatChoices(
                        mode=first_chat_mode(mode, opening.mode_audit),
                        model=model_ref,
                        effort=level,
                        speed=speed,
                        approvals=approval_mode,
                        goal_mode=with_goal_mode,
                    ),
                )
                chats = await runtime.store.chat_choices(thread_id)
            # The name of the agent a message went to, for the conversation that shows its answer as its message (item
            # 668). A helper an agent's run delegated to carries the agent's id too (item 553), but it is no message to
            # the agent: it is named as a helper.
            agent_name: str | None = None
            if agent_id is not None and source == TEAM_SOURCE:
                with contextlib.suppress(NotFoundError):
                    agent_name = (await runtime.store.get_agent(agent_id)).name
            await runtime.bus.emit(
                run.id,
                "run_queued",
                {
                    "goal": goal,
                    "thread_id": run.thread_id,
                    "mode": mode,
                    **({} if opening.mode_audit is None else opening.mode_audit.event_data()),
                    "model": model_ref,
                    CHAT_MODEL: None if chats is None else chats.model,
                    CHAT_APPROVALS: await self._chat_approvals(await self._chat_of(run.thread_id)),
                    "effort": asked_level,
                    "speed": speed,
                    "approvals": approval_mode,
                    "goal_mode": with_goal_mode,
                    "parent_run_id": parent_run_id,
                    "agent_id": agent_id,
                    "agent_name": agent_name,
                    "tainted": starts_tainted,
                    "opening_from_outside": opening.tainted,
                    # The phone draws a run it heard of here before it has read the run's record.
                    "goes_on": opening.goes_on,
                    **({} if opening.answers_run is None else {ANSWERS_RUN: opening.answers_run}),
                    "models": {"steps": model_ref},
                },
                True,
            )
            # The chat and the source the marks below are read from: the run's own, or, for a resumed helper whose
            # parent ended (item 1668), that parent's, as its gate read them when it started. A delegated run takes
            # its parent's from the parent's gate.
            marked_by: tuple[str, str] | None = (
                (thread_id, source)
                if parent_run_id is None
                else None
                if ended_parent is None
                else (ended_parent.thread_id, ended_parent.source)
            )
            # A chat Dot opened on its own initiative (item 850): its runs, the ones the owner's answers start there
            # among them, and their helpers ask the owner before a message, a post or a release, in every mode but
            # yolo; a payment every run asks (item 2140).
            opener: str | None = None if marked_by is None else await runtime.store.opened_by(marked_by[0])
            # The source the run's chain began with (item 2016's origin): a resumed run's is the run it resumes, a
            # resumed helper's the run at the top of its delegations.
            origin: str | None = None if marked_by is None else await self._origin(marked_by[1], ended_parent, opening)
            # For what Dot resumes on its own (item 2027), the marks below are read from the run its work began with: a
            # helper whose parent ended, and a run the daemon resumed as it started, are not the owner's word, and were
            # marked by "resume" or the parent's own source as runs of the owner's there to answer. The walk back stops
            # at a resume the owner made by hand (the security review), which is their word. A run the owner resumes by
            # hand is theirs, there to answer, as before (docs/safety.md). From the run's own source when the origin
            # cannot be read.
            by_dot: bool = ended_parent is not None or (opening.resumed is not None and opening.resumed.automatic)
            dot_origin: str | None = await self._dot_origin(ended_parent, opening) if by_dot else None
            marked_source: str | None = (
                None if marked_by is None else dot_origin if dot_origin is not None else marked_by[1]
            )
            owners_word: bool = (
                (parent is not None and parent.gate.owners_word)
                if marked_by is None
                else marked_source == INITIATIVE_SOURCE or opener == INITIATIVE_SOURCE
            )
            # A chat the owner opened (item 860), whatever started the run there (a schedule a run of the chat made goes
            # on in it: the third pre-push review of item 860): a note of a run of Dot's own initiative may reach it
            # (``note_chat``). A chat of a schedule, a watcher or Dot's own is not. A delegated run takes its parent's.
            owners_chat: bool = (
                (parent is not None and parent.gate.owners_chat)
                if marked_by is None
                else not owners_word and opener not in _NOBODY_WATCHES
            )
            # Whether the owner is there to answer: a run of theirs is; one a schedule, a watcher or a notice started is
            # not, and in a chat of Dot's own initiative it keeps a message, a post or a release for their yes rather
            # than waits (item 922).
            owner_there: bool = (
                (parent is not None and parent.gate.owner_there)
                if marked_by is None
                else marked_source not in _NOBODY_WATCHES
            )
            # Whether nobody started the run (item 2016): its processes keep the sandbox in every mode. A delegated run
            # is as its parent; a resumed one as the run its chain began with; one whose parent is not known is; one a
            # saved secret starts as the run that asked for it (``opening.unattended``), and what goes on from it too.
            still_unattended: bool = opening.unattended or await self._goes_on_unattended(ended_parent, opening)
            unattended: bool = (
                (parent is None or parent.gate.unattended)
                if marked_by is None
                else still_unattended or await self._unattended(marked_by[0], run.id, origin, opener)
            )
            # Whether the run's work began with a request spoken to Dot (item 2652): its messages, posts, releases and
            # deletions wait for the owner's tap in every mode. A delegated run is as its parent; a resumed one as the
            # run its chain began with, or the run it resumes or the ended parent it goes on from when one of them
            # asked so (a spoken request steered into it, a schedule's firing a spoken task made); a schedule's firing
            # as the run that made the schedule (``opening.spoken``).
            spoken: bool = (
                (parent is not None and parent.gate.spoken)
                if marked_by is None
                else opening.spoken
                or await self._spoken(marked_by[0], run.id, origin if origin is not None else marked_by[1])
                or await self._goes_on_spoken(ended_parent, opening)
            )
            gate: RunGate = RunGate(
                runtime.store,
                runtime.bus,
                runtime.approvals,
                run.id,
                run.mode,
                runtime.config.policy.preset,
                runtime.config.policy.pace,
                runtime.config.policy.spend,
                approval_mode,
                reviewer_for(
                    runtime.router,
                    runtime.main_model.current(),
                    runtime.config.agent.model_call_timeout_s,
                    f"{thread_id}:review",
                    run.id,
                ),
                instructions,
                runtime.site_locks,
                taint_check=runtime.config.policy.yolo_taint_check,
                owners_word=owners_word,
                owners_chat=owners_chat,
                owner_there=owner_there,
                unattended=unattended,
                # A run nobody started keeps from Dot's own tools what its sandbox seals (item 2026).
                seal=runtime.sandbox.seal_for(unattended),
                spoken=spoken,
                # The chat whose "don't ask again" answers its questions (item 866): a delegated run's parent's.
                chat_id=(parent.gate.chat_id if parent is not None else None) if marked_by is None else marked_by[0],
            )
            if starts_tainted:
                gate.taint()
            # Kept with a run whose own source and chat do not say it, so a later reader has not to work it out from
            # the chat's runs again, among which newer ones may stand by then.
            hidden: bool = marked_by is not None and unattended and not unattended_origin(origin, opener)
            await self._keep_start_marks(run.id, spoken, hidden, opening.wait_noted)
            await self._keep_taken_plan(run.id, opening)
            await self._keep_asks(gate, parent, parent_run_id, thread_id, source)
            # The owner wrote in the chat, and their run is about to start: what a deleted run left marked there is
            # theirs to have read now (item 952). Cleared before the run's task starts, as every write of its start is
            # (item 2523): a write the store refuses there ends the run as one that never started, and its caller
            # (the queue) keeps the message; past the start, the run is under way and nothing may say it is not. The
            # mark stays cleared then: the owner wrote in the chat, so the kept message runs later as their own.
            if _owners_message(parent, source, opening) and await runtime.store.thread_tainted(thread_id):
                await runtime.store.clear_thread_taint(thread_id)
            cancel: asyncio.Event = asyncio.Event()
            inbox: RunInbox = run_inbox(runs_on=model_ref)
            finished: asyncio.Event = asyncio.Event()
            # Started eagerly: the body runs up to its first wait before this returns, so a stop that comes before the
            # run's first step lands inside it and ends it as any stop does (a task cancelled before it started never
            # runs its body).
            task: asyncio.Task[None] = asyncio.Task(
                self._drive(run, gate, cancel, inbox, opening, finished),
                loop=asyncio.get_running_loop(),
                name=run.id,
                eager_start=True,
            )
            handle: RunHandle = RunHandle(run.id, thread_id, parent_run_id, task, gate, cancel, inbox, finished)
            self._register_drive(handle, opening)
            registered = True
            stopped: bool = self._end_stopped_start(run.id, entered, scope)
            self._watch_asks()
            if parent_run_id is None and not stopped and self._untold.get(thread_id):
                await self._hand_reports_to_new_run(thread_id, run.id)
            if parent_run_id is None:
                await self._task_run_started(run, opening.from_run_id)
            return run, handle
        finally:
            try:
                if not registered:
                    await uncancelled(self._end_unstarted(run))
            finally:
                del self._launching[run.id]
                launched.set()

    async def _keep_asks(
        self, gate: RunGate, parent: RunHandle | None, parent_run_id: str | None, thread_id: str, source: str
    ) -> None:
        """Say where the run of ``gate`` keeps what it asks the owner. A step it hands to the owner, or a question for
        their yes, that nobody answers in time is kept for them where [policy] unanswered says so (items 482, 483): in
        its chat; a delegated run keeps them where the run that delegated it does, so that the answer reaches the run at
        the top (item 485); never in an eval. A yolo run keeps them too: the one step it asks, a payment (item 2140), is
        kept as a run that asks keeps it."""
        if parent_run_id is not None:
            gate.keep_for(None if parent is None else parent.gate.parking)
            # A helper keeps its sends where the run that delegated it does (item 922), and leaves its checks there.
            gate.keep_sends_for(None if parent is None else parent.gate.send_parking)
            gate.leave_checks_for(None if parent is None else parent.gate.check_parking)
            gate.keep_vault_for(None if parent is None else parent.gate.vault_parking)
            return
        schedule_id: str | None = await self._runtime.store.schedule_of_thread(thread_id)
        parking: Parking | None = parking_for(
            self._runtime.config.policy, source == EVAL_SOURCE, thread_id, schedule_id
        )
        gate.keep_for(parking)
        # A run keeps its sends for the owner's yes, whatever [policy] unanswered says (item 922): at once in a chat of
        # Dot's own initiative that nobody watches, else once nobody answered in time; and the run their yes starts
        # there takes it.
        if source != EVAL_SOURCE:
            gate.keep_sends_for(send_parking(thread_id, schedule_id))
            gate.leave_checks_for(check_parking(self._runtime.config.policy, thread_id, schedule_id))
            # "May the saved key be used?" is kept too, whatever unanswered says (item 4214), for as long as a
            # kept step waits.
            gate.keep_vault_for(check_parking(self._runtime.config.policy, thread_id, schedule_id))

    async def _stored_run(self, store_run: Callable[[], Awaitable[RunRecord]]) -> RunRecord:
        """Store a new run with ``store_run`` (:meth:`Store.create_run`). A chat on which the run of a ``dotx`` command
        that died is still at work, or whose queued message such a command claimed and never started, refuses it until
        that run is closed or that claim ended: the daemon clears both (:meth:`close_runs_of_dead_commands`, item
        4005) and stores the run then; a run or claim of a process that lives keeps the refusal. A ``dotx`` command
        leaves that to the daemon, as it leaves what follows such an end (a chat's queue)."""
        try:
            run: RunRecord = await store_run()
        except RunConflict:
            if self._leaves_queues or await self.close_runs_of_dead_commands() == 0:
                raise
            run = await store_run()
        bind_run(run.id, run.thread_id, run.source, run.mode)
        return run

    async def _end_unstarted(self, run: RunRecord) -> None:
        """End a run whose start failed after it was stored, before its task was registered: failed, stored as every
        end is, with its ``run_finished`` event, and told to the pages that showed it queued. An end the store
        refuses is logged and left to :meth:`store_left_ends`: the error of the start is the one that goes on."""
        ending: Ending = classify_ending("failed", RESULT_NOT_STARTED)
        data: JsonObject = {"status": "failed", "result": RESULT_NOT_STARTED, "needs": "", "end_reason": ending}
        try:
            ended: EventRecord | None = await self._runtime.store.end_run(run.id, "failed", RESULT_NOT_STARTED, data)
        except DotError as exc:
            log.error("run_end_not_recorded", run_id=run.id, status="failed", error=exc.message, context=exc.context)
            self._left_ends[run.id] = _LeftEnd(
                run=run, status="failed", result=RESULT_NOT_STARTED, needs="", data=data, reason=ending
            )
            return
        if ended is not None:
            self._runtime.bus.publish(ended)

    async def _instructions_for(
        self, own: tuple[OwnerWord, ...], thread_id: str, parent_run_id: str | None, parent: RunHandle | None
    ) -> tuple[OwnerWord, ...]:
        """What the user has told a run that is about to start, which is all a reviewer takes as authority: the words
        each of the thread's earlier runs recorded as its start carried them (item 2611; none for a run of Dot's words,
        nor for the run a resume goes on from, which the thread holds already) and the run's ``own``, each once; or,
        for a delegated run, what its parent was told (its own goal was written by the parent and is not an
        instruction). Never a goal read back: a schedule a run made, or the run an answer goes on from, holds Dot's
        wording there."""
        if parent_run_id is not None:
            return () if parent is None else parent.gate.words
        recent: list[RunRecord] = await self._runtime.store.list_runs(THREAD_INSTRUCTION_RUNS, thread_id)
        earlier: list[OwnerWord] = [
            word for record in reversed(recent) if record.parent_run_id is None for word in record.owner_words
        ]
        return without_repeats((*earlier, *own))

    async def _instructions_before(self, parent: RunRecord) -> tuple[OwnerWord, ...]:
        """What the owner had told the run ``parent`` when it started, read again from its chat
        (:meth:`_instructions_for` as it was then): the words the chat's runs up to it recorded (item 2611).
        For a helper resumed after that run ended (item 1668), which takes them as its parent's gate held them."""
        recent: list[RunRecord] = await self._runtime.store.list_runs(THREAD_INSTRUCTION_RUNS, parent.thread_id)
        return without_repeats(
            tuple(
                word
                for record in reversed(recent)
                if record.parent_run_id is None and record.created_at <= parent.created_at
                for word in record.owner_words
            )
        )

    async def firing_effort(self, model: str | None, effort: Effort) -> Effort | None:
        """The level a schedule's firing on ``model`` (None: the main model) runs at: its own, or, when the model does
        not offer it, the one :func:`~dotagent.llm.traits.effective_effort` takes for it, the same as a run's own calls
        and a standby model take (items 882 and 1307); ``None`` for a model with no choice. A schedule lives for weeks
        and its model's levels change; on the owner's Mac a schedule made in a chat kept that chat's ``medium``, which
        DeepSeek does not offer, and every firing failed to start until the schedules were deleted. A level chosen for
        a chat's run is still refused at once (:meth:`_check_effort`)."""
        return await self._firing_effort(parse_model_ref(model if model is not None else self.main_model()), effort)

    async def _firing_effort(self, ref: ModelRef, effort: Effort) -> Effort | None:
        info: ModelInfo = await self._runtime.router.model_info(ref)
        if _offers(info, effort):
            return effort
        return effective_effort(info.efforts, effort)

    async def chat_message_choices(self, thread_id: str, sent: MessageChoices, named: Set[str]) -> MessageChoices:
        """The choices a message to the chat ``thread_id`` starts with (item 2071, :func:`message_choices`): each one
        its request left out (``named`` are those it set) is the chat's. A level taken from the chat is given only when
        the model it starts on (the chat's, or the default one) offers it, as the composer gives it (item 116): the
        level a chat kept from its first run is the one that run resolved, which a model without levels refuses."""
        chosen: MessageChoices = message_choices(sent, named, await self._runtime.store.chat_choices(thread_id))
        if chosen.effort is None or "effort" in named or "model" in named:
            return chosen
        # The model is asked for its levels only once it can answer: one that cannot is refused by name, as a message
        # on it is (:meth:`check_model_answers`), not with the bare error of its provider.
        await self.check_model_answers(parse_model_ref(self.main_model() if chosen.model is None else chosen.model))
        if await self._level_offered(chosen.model, chosen.effort):
            return chosen
        return chosen.model_copy(update={"effort": None})

    async def _level_offered(self, model: str | None, effort: Effort) -> bool:
        """Whether ``model`` (``None`` for the default one) offers the level ``effort``."""
        info: ModelInfo = await self._runtime.router.model_info(
            parse_model_ref(self.main_model() if model is None else model)
        )
        return _offers(info, effort)

    async def _check_effort(self, ref: ModelRef, effort: Effort) -> None:
        """A level chosen for a run has to be one the model offers (a model with fewer than two has no choice)."""
        info: ModelInfo = await self._runtime.router.model_info(ref)
        if not _offers(info, effort):
            raise ConfigError(
                "the model does not offer that reasoning effort",
                {"model": ref.label, "effort": effort, "offered": list(info.efforts)},
            )

    async def check_model_answers(self, ref: ModelRef) -> None:
        """Refuse a message for the model ``ref`` while its provider cannot be used at all: no key is set for it, the
        program it runs on is not installed, or the service retired the model. Nothing is started or queued, so the
        message stays where the owner typed it, and the error names the model and the default model they may send it
        on instead; the default's own trouble is not told here, its run says it. A model the provider merely does not
        list is not refused: a list can lag behind what the provider answers."""
        problem: str | None = await self._model_problem(ref)
        if problem is None:
            return
        fallback: ModelRef = parse_model_ref(self.main_model())
        offered: str | None = (
            None if fallback == ref or await self._model_problem(fallback) is not None else fallback.label
        )
        instead: str = "" if offered is None else f" Send it on {offered}, or the default model."
        raise ModelUnavailableError(
            f"{ref.label} cannot answer this message: {problem}.{instead}",
            {"model": ref.label, "problem": problem, "fallback": offered},
        )

    async def _model_problem(self, ref: ModelRef) -> str | None:
        """Why ``ref``'s provider cannot answer at all, in plain words, or ``None``."""
        try:
            connector: ChatProvider = await self._runtime.router.provider(ref.provider)
        except MissingSecretError:
            return f"no {ref.provider} key is set"
        except (OpenCodeMissing, ClaudeCodeMissing) as error:
            return f"{ref.provider} is not installed or not signed in ({error.message})"
        if isinstance(connector, OllamaProvider):
            for retirement in connector.retired():
                if retirement.model == ref.model:
                    return "the service retired it" + (
                        "" if retirement.use is None else f"; it suggests {retirement.use}"
                    )
        return None

    async def _check_once(self, ref: ModelRef, once: OneMessage | None) -> None:
        """A choice for one message (item 251) is offered by a model that has the level it asks for."""
        if once is not None:
            await self._check_effort(ref, ONE_MESSAGE_LEVELS[once])

    def _place_for(self, run: RunRecord) -> AbstractAsyncContextManager[None]:
        if self._slots is None or run.source in (DELEGATE_SOURCE, TEAM_SOURCE):
            return nullcontext()
        return self._slots

    async def _drive(
        self,
        run: RunRecord,
        gate: RunGate,
        cancel: asyncio.Event,
        inbox: RunInbox,
        opening: RunOpening,
        finished: asyncio.Event,
    ) -> None:
        """Task body and failure boundary of one run.

        Every way a run can end is turned into a stored status plus an event. A run that one of Dot's errors ends keeps
        the error's message as its result, which the pages, the push and ``dotx run`` show, and the error's context (a
        provider's request and answer) with its ``run_finished`` event and in the log. Unexpected exceptions are logged
        with their traceback and recorded as a failed run; they are not hidden, because nothing awaits this task. The
        inbox is shut as the run ends, before anything awaits, so that what is sent from then on is refused, and answers
        the run got too late to read are kept in its thread (:meth:`_keep_answers`). The handle is released and
        ``finished`` is set even when recording the end fails (:meth:`_close`), so a waiter and the thread never hang;
        Last, the run's chat moves its
        queue on (:meth:`_follow_queue`), once the run no longer holds the chat, whatever a step after the end raised
        (logged as ``run_tail_failed``); a stop that came while the end was
        recorded holds the queue, as any stop does.
        """
        runtime: Runtime = self._runtime
        end: _DriveEnd = _DriveEnd()
        side_tasks: list[asyncio.Task[None]] = []
        try:
            async with self._place_for(run):
                end = await self._run_in_place(run, gate, cancel, inbox, opening, side_tasks)
        except asyncio.CancelledError:
            end = _DriveEnd(status="cancelled", result=self._stop_result(run.id))
        except DotError as exc:
            end = _dot_error_end(exc, self._stop_result(run.id))
            _log_dot_error(run.id, exc)
        except Exception as exc:
            end = _crash_end(exc)
            log.exception("run crashed", run_id=run.id)
        finally:
            for task in side_tasks:
                task.cancel()
            runtime.peers.end(run.id)
            inbox.shutdown()
            await _to_its_end(self._stop_untold(run.id, inbox.unread()))
            if _settles_detached(end.status, run.id, self._detached.values()):
                await _to_its_end(self._wait_detached_of(run.id) if self._stopping else self._stop_detached_of(run.id))
            # Read before the end is recorded: a stop from here on holds what this end would start (item 3722).
            ended_at: StopMarks = self._stop_marks()
            recorded: bool = await self._close(
                run,
                end.status,
                end.result,
                end.needs,
                end.error,
                inbox,
                finished,
                end.restated,
                end.goal_blocked,
                end.pending_questions,
                end.pending_approvals,
                end.wait_noted,
                end.given_reason,
                end.assessment,
            )
        with self._entering(ended_at):
            await self._run_tail(run, end, recorded, cancel)

    async def _run_in_place(
        self,
        run: RunRecord,
        gate: RunGate,
        cancel: asyncio.Event,
        inbox: RunInbox,
        opening: RunOpening,
        side_tasks: list[asyncio.Task[None]],
    ) -> _DriveEnd:
        """Start ``run`` once it holds a concurrency place, run its harness, and assess the outcomes its end owes."""
        runtime: Runtime = self._runtime
        # No run works before the MCP servers of the daemon's start stand (item 4260), so that its tools and prompt do
        # not change under it. Every run passes here; it stays queued meanwhile, and a stop ends the wait at once.
        await runtime.mcp.ready()
        if opening.picks.plugins and run.created_at <= runtime.mcp.stood_at:
            # Its message was taken while they connected: what it picked is judged again, now that they stand.
            await self._check_picks(
                opening.picks, run.mode, parse_model_ref(run.model), run.agent_id, run.approvals, run.source
            )
        if not await runtime.store.set_run_status(run.id, "running"):
            raise RunAlreadyEnded("the run ended before it started", {"run_id": run.id})
        await runtime.bus.emit(
            run.id,
            "run_started",
            {"model": run.model, "parent_run_id": run.parent_run_id, "thread_id": run.thread_id},
            True,
        )
        await declare_owed(
            runtime.bus, runtime.store, run, None if opening.resumed is None else opening.resumed.from_run_id
        )
        await _start_side_tasks(runtime, run, side_tasks)
        if run.parent_run_id is None:
            self._listen(run.id, run.source, tuple(word.text for word in run.owner_words if word.kind == "typed"))
        # No run works before the saved keys' values are masked (item 4079), so that none meets one in the open.
        await runtime.saved_keys.masked()
        agent: AgentRun = AgentRun(runtime, run, gate, cancel, inbox, self, opening, len(gate.words))
        runtime.peers.begin(run.id, run.thread_id, run.goal)
        runtime.browsers.unattended(run.thread_id, await self._nobody_watches(run))
        outcome: RunOutcome = await run_way(parse_model_ref(run.model).provider)(agent)
        inbox.close_notes()
        return _outcome_end(outcome, await assessment_of(runtime.store, run.id))

    async def _run_tail(
        self,
        run: RunRecord,
        end: _DriveEnd,
        recorded: bool,
        cancel: asyncio.Event,
    ) -> None:
        """Run the cleanup steps after ``run`` closes (:meth:`_drive`), then advance its chat queue."""
        status: RunStatus = end.status
        # Before anything awaits, and with no await since ``_close`` let the handle go: from here until this end is
        # followed, another task's end must not free this thread's queue (item 3454, :meth:`_free_tasks`). A
        # delegated run's end decides no queue, and a process that leaves the queues to the daemon follows none.
        if recorded and not self._stopping and run.parent_run_id is None and not self._leaves_queues:
            self._ends_to_follow[run.id] = run.thread_id
        try:
            if recorded:
                # A Stop before the end was recorded shows only in ``cancel``; the daemon's own end is no Stop.
                if status == "failed" and (self._stopping or not cancel.is_set()):
                    await self._tail_step(run, status, "arm_resume", partial(self._arm_plan_limit_resume, run))
                await self._tail_step(
                    run, status, "after_recorded_end", lambda: self._after_recorded_end(run, status, end.result)
                )
            if not self._stopping:
                await self._tidy_after_run(run, status, end.needs)
            await self._tail_step(run, status, "unattended", lambda: self._end_unattended(run.thread_id))
        finally:
            try:
                if recorded and not self._stopping:
                    # Nothing awaits a run's task: a queue that cannot be moved on is logged here and stays as it was.
                    try:
                        await self._follow_queue(run, _queue_status(status, cancel.is_set()))
                    except Exception:
                        log.exception("queue_not_followed", run_id=run.id, thread_id=run.thread_id)
            finally:
                # Whatever following came to, this end no longer holds the thread's queue back from a free task:
                # an error there must not leave the thread held for good (item 3454).
                self._ends_to_follow.pop(run.id, None)

    async def _tidy_after_run(self, run: RunRecord, status: RunStatus, needs: str) -> None:
        """The steps after a run's end that tidy the Mac (:meth:`_drive`), each logged on its own (:meth:`_tail_step`).
        The tabs the run left (items 696 and 2152) close, unless it ended needing the owner in one of them: before the
        queue moves on, so that the chat's next run starts tidy, and never in another chat's tabs. And the front of the
        Mac goes back to the application the run took it from (item 702)."""
        runtime: Runtime = self._runtime
        await self._tail_step(
            run,
            status,
            "browsers",
            lambda: runtime.browsers.end_of_run(
                run.thread_id, tab_kept_after_run_s(run, needs, runtime.config.browser)
            ),
        )
        await self._tail_step(run, status, "desktop", lambda: runtime.desktop.end_of_run(run.thread_id))

    async def _tail_step(
        self, run: RunRecord, status: RunStatus, step: str, work: Callable[[], Awaitable[object]]
    ) -> None:
        """One of the steps after a run's end (:meth:`_drive`): what it raises is logged with the run and the step's
        name, and the steps after it still run."""
        try:
            await work()
        except Exception:
            log.exception("run_tail_failed", run_id=run.id, thread_id=run.thread_id, status=status, step=step)

    async def _end_unattended(self, thread_id: str) -> None:
        """The chat's browser is watched again: its run, which nobody watched, is over."""
        self._runtime.browsers.unattended(thread_id, False)

    async def _nobody_watches(self, run: RunRecord) -> bool:
        """Whether nobody watches ``run`` (item 699): a schedule's, a watcher's, or a helper of one."""
        if run.source in UNWATCHED_SOURCES:
            return True
        if run.parent_run_id is None:
            return False
        parent: RunRecord = await self._runtime.store.get_run(run.parent_run_id)
        return self._runtime.browsers.is_unattended(parent.thread_id)

    def _stop_result(self, run_id: str) -> str:
        """Why a run that was cancelled ended: the daemon stopped, the owner's emergency stop, the end of the ``dotx``
        command that drove it, or a plain stop."""
        if self._stopping:
            return RESULT_SHUTDOWN
        if run_id in self._emergency:
            return RESULT_EMERGENCY_STOPPED
        if run_id in self._cutting:
            return RESULT_PROCESS_ENDED
        return RESULT_STOPPED

    async def _close(
        self,
        run: RunRecord,
        status: RunStatus,
        result: str,
        needs: str,
        error: JsonObject | None,
        inbox: RunInbox,
        finished: asyncio.Event,
        restated: tuple[int, ...],
        goal_blocked: bool,
        pending_questions: int,
        pending_approvals: int,
        wait_noted: bool,
        given_reason: Ending | None,
        assessment: OutcomeAssessment | None,
    ) -> bool:
        """Record the end of the run (:meth:`_record_end`), then release its handle and set ``finished`` whatever
        happens; returns whether the end was recorded. A stop that comes meanwhile waits for the record and stops
        nothing more, so what follows the end still happens (:func:`_to_its_end`). Nothing awaits a run's task, so a
        failure to record it is logged here with its traceback; an end the store refused is stored later
        (:meth:`store_left_ends`), and the run stays as the store has it until then."""
        try:
            recorded: bool = await _to_its_end(
                self._record_end(
                    run,
                    status,
                    result,
                    needs,
                    error,
                    inbox,
                    restated,
                    goal_blocked,
                    pending_questions,
                    pending_approvals,
                    wait_noted,
                    given_reason,
                    assessment,
                )
            )
            # The orders a Stop ends are ended under the same shield: a second stop meanwhile cuts nothing short (the
            # pre-push review of item 907). An end not stored, as the run had ended already, follows nothing twice.
            if recorded:
                await _to_its_end(self._stop_orders_with(run, status, result))
            return recorded
        except Exception:
            log.exception("run_end_not_recorded", run_id=run.id, status=status)
            return False
        finally:
            self._handles.pop(run.id, None)
            # A run that ends held ends its hold too: no batch of the owner's input begins after, and what it left
            # pressed is let go, by the last batch under way or here, waiting on nothing (item 479).
            self._end_hold(run.id, run.thread_id)
            self._emergency.discard(run.id)
            self._cutting.discard(run.id)
            finished.set()

    async def _stop_orders_with(self, run: RunRecord, status: RunStatus, result: str) -> None:
        """The work orders of a chat whose run was stopped stop with it (item 907, :meth:`WorkDesk.lead_ended`): a run
        another run delegated has no chat of orders of its own. What goes wrong there is logged, and the end of the run
        stands."""
        if run.parent_run_id is not None or status != "cancelled":
            return
        try:
            await self.desk.lead_ended(run, classify_ending(status, result))
        except Exception:
            log.exception("work_orders_not_stopped", run_id=run.id, thread_id=run.thread_id)

    async def _expire_stopped_asks(self, run: RunRecord, status: str) -> None:
        """A stopped run waits for nobody (item 3580): when ``status`` is ``cancelled`` its open question cards
        expire and their pages are told. A failure is logged with its cause and does not keep the run's end from
        being recorded. So do those of the runs it goes on from, whose task was stopped with it. The daemon's own stop
        is none of the owner's: the cards stay (item 4382)."""
        if status != "cancelled" or self._stopping:
            return
        try:
            await self._runtime.approvals.expire_left(run.id)
            for card in [] if run.parent_run_id is not None else await self._cards_of_task(run):
                await self._runtime.approvals.expire_card(card, f"run {run.id}, which went on with it, was stopped")
        except Exception:
            log.exception("run_left_asks_not_expired", run_id=run.id)

    async def _record_end(
        self,
        run: RunRecord,
        status: RunStatus,
        result: str,
        needs: str,
        error: JsonObject | None,
        inbox: RunInbox,
        restated: tuple[int, ...],
        goal_blocked: bool,
        pending_questions: int,
        pending_approvals: int,
        wait_noted: bool,
        given_reason: Ending | None,
        assessment: OutcomeAssessment | None,
    ) -> bool:
        """Store how the run ended and tell about it: its waiters are released, the answers that reached its inbox
        (shut by :meth:`_drive`) too late are kept, the status and result are stored with the scores of the notes it
        used and its ``run_finished`` event in one write (:meth:`Store.end_run`), and the event is sent. The event keeps
        ``error``, the message and the context of the error that ended the run, when one did. An end the store refuses
        is kept to be stored later (:meth:`store_left_ends`)."""
        runtime: Runtime = self._runtime
        runtime.approvals.release_run(run.id)
        await self._expire_stopped_asks(run, status)
        # The secrets Dot holds are masked in the answer, in what it needs and in the error as in each step (item 690);
        # a secrets file that cannot be read withholds them and still lets the end be stored (item 3723).
        words: _EndWords = _end_words(result, needs, error, await _held_at_end(run.id))
        clean: str = words.result
        needed: str = words.needs
        # The reason the code that ended it gave (item 2581's ``partial``), else the one the status and result tell.
        ending: Ending = classify_ending(status, words.told) if given_reason is None else given_reason
        # Why it ended, in the store's own words (`store/endings.py`), so that a page says the reason without reading it
        # out of the answer (the owner's report of 2026-11-30: a failed run's line said its answer's first heading, and
        # a refusal of the goal check read as a fault of Dot's).
        data: JsonObject = {"status": status, "result": clean, "needs": needed, "end_reason": ending}
        if ending == "owner_wait":
            # Done as far as it can go, waiting on the owner (item 2070): the pages say "Waiting for you", not done.
            # The cards that validated the wait (item 2502): a question or an approval still open, or neither when the
            # finish said what it needs or a schedule's note already asked.
            data["waiting"] = True
            data["pending_questions"] = pending_questions
            data["pending_approvals"] = pending_approvals
            data["wait_noted"] = wait_noted
        if goal_blocked:
            data["goal_blocked"] = True
        if words.error is not None:
            data["error"] = words.error
        if restated:
            # The steps of the replies the answer restates, which the run's page leaves out (item 620).
            data["restated"] = list(restated)
        if assessment is not None:
            # What the record showed of the outcomes it owed, bound to this end in the same write (item 2581).
            data[ASSESSMENT_KEY] = assessment.model_dump(mode="json")
        try:
            try:
                await self._keep_answers(run, status, [inbox.get_nowait() for _ in range(inbox.qsize())])
            except (DotError, sqlite3.Error, OSError):
                # The end is recorded whatever keeping what the run read too late came to: what could not be kept is
                # logged with its message, and the chat's queue still moves on (item 2737). The store's reads raise
                # sqlite's own errors, as its writes do not (item 3070): one of them there left the run at work
                # until the daemon's next start.
                log.exception("late_messages_not_kept", run_id=run.id, status=status)
            # On disk before the writes: a daemon that stops before the store takes the end still has it (item 4086).
            await self._keep_end(run.id, status, clean, data, ending)
            # Before the end itself: if that write is refused, the row is already ``ending``, not running.
            await runtime.store.mark_run_ending(run.id)
            ended: EventRecord | None = await runtime.store.end_run_as(run.id, status, clean, data, ending)
        except (DotError, sqlite3.Error, OSError):
            self._left_ends[run.id] = _LeftEnd(
                run=run, status=status, result=clean, needs=needed, data=data, reason=ending
            )
            raise
        if ended is not None:
            runtime.bus.publish(ended)
        await self._forget_end(run.id)
        if ended is None:
            # The run was closed while it worked (its command's process seemed gone): that end stands, and was told
            # and followed then; this one is not stored over it (item 1045).
            log.warning("run_end_already_recorded", run_id=run.id, status=status)
            return False
        return True

    async def _keep_end(self, run_id: str, status: RunStatus, result: str, data: JsonObject, reason: Ending) -> None:
        """Keep the decided end of ``run_id`` on disk (item 4086, :mod:`dotagent.agent.kept_ends`). A file that cannot
        be written is logged and the store is written all the same: the run is then recovered as interrupted should
        the daemon stop first."""
        try:
            end: KeptEnd = KeptEnd(
                run_id=run_id, status=status, result=result, data=data, reason=reason, finished_at=time.time()
            )
            await asyncio.to_thread(keep_end, run_ends_dir(), end)
        except (OSError, ValueError) as error:
            log.warning("run_end_not_kept_on_disk", run_id=run_id, error_type=type(error).__name__)

    async def _forget_end(self, run_id: str) -> None:
        """Remove what is on disk for a run whose end the store holds. What stays is removed by a later look."""
        try:
            await asyncio.to_thread(forget_end, run_ends_dir(), run_id)
        except OSError as error:
            log.warning("kept_end_not_removed", run_id=run_id, error_type=type(error).__name__)

    async def _ends_to_store(self, gone: Sequence[str | None]) -> list[tuple[RunRecord, KeptEnd]]:
        """The kept ends whose runs the processes that are gone (``gone``) left at work, each with its run. What is
        kept for a run that ended or is gone is removed."""
        store: Store = self._runtime.store
        kept: list[str] = await asyncio.to_thread(kept_run_ids, run_ends_dir())
        if not kept:
            return []
        left: set[str] = await store.runs_left_by(gone)
        found: list[tuple[RunRecord, KeptEnd]] = []
        for run_id in kept:
            try:
                run: RunRecord = await store.get_run(run_id)
            except NotFoundError:
                await self._forget_end(run_id)
                continue
            except (DotError, sqlite3.Error):
                # A row that cannot be read is the store's to deal with, never a reason to stop a start.
                log.exception("kept_end_run_not_read", run_id=run_id)
                continue
            if run.status not in OCCUPIED_STATUSES:
                await self._forget_end(run_id)
            elif run_id in left:
                end: KeptEnd | None = await asyncio.to_thread(read_end, run_ends_dir(), run_id)
                if end is not None:
                    found.append((run, end))
        return found

    async def _store_kept_ends(self, gone: Sequence[str | None]) -> list[EventRecord]:
        """Store the ends that processes that are gone (the owners of ``gone``) decided and did not store (item 4086),
        those of delegated runs first, tell each, and stop the work orders of a chat whose run was stopped. An end the
        store refuses here too stays unstored, and its run is closed as interrupted like one with no file. Returns
        their ``run_finished`` events."""
        store: Store = self._runtime.store
        found: list[tuple[RunRecord, KeptEnd]] = await self._ends_to_store(gone)
        stored: list[EventRecord] = []
        for run, end in sorted(found, key=lambda pair: pair[0].parent_run_id is None):
            try:
                event: EventRecord | None = await store.end_run_as_at(
                    run.id, end.status, end.result, end.data, end.reason, end.finished_at
                )
            except (DotError, sqlite3.Error, OSError):
                log.exception("kept_end_not_stored", run_id=run.id, status=end.status)
                continue
            if event is not None:
                # Told at once, with nothing awaited since the write: the relay of other processes' events then
                # passes it by, and it is told and followed once.
                self._runtime.bus.publish(event)
            await self._forget_end(run.id)
            if event is not None:
                log.info("kept_end_stored", run_id=run.id, status=end.status)
                await self._stop_orders_with(run, end.status, end.result)
                stored.append(event)
        return stored

    async def _follow_queue(self, run: RunRecord, status: RunStatus) -> None:
        """Move the queue of a run's chat on as the run ends: an end done, and a failed end but for the ones that wait
        for the owner (item 3129, :func:`~dotagent.store.endings.queue_moves_on`: a stop, the emergency stop, a model
        refusal, a limit, a stall, a cut-off), starts its next message (:meth:`_drain`); with none waiting, an end
        done also starts the run that tells the chat of a command in the background that ended in the run's last step
        (:meth:`_tell_ended_commands`), and a failed end leaves such a command to the next run of the chat, which is
        told at its first step. An end that waits for the owner holds the queue until they resume it. A failed end a
        try helps is tried once more first (item 3251, :meth:`_retry_transient`), and the queue moves on as that run
        ends. A delegated run leaves it alone, and so does a process that leaves the queues to the daemon
        (:meth:`leave_queues`). A run stopped for a queued message sent now (:meth:`send_queued_now`) starts that
        message, however it ended."""
        sent_now: bool = run.id in self._sent_now
        self._sent_now.discard(run.id)
        # A Stop since the run ended holds the queue as one that came while the end was recorded does, and nothing
        # this end would start does (item 3722).
        if await self.stopped_since_entry(run.thread_id):
            status, sent_now = "cancelled", False
        action: FollowAction | FailedFollowAction = follow_queue_action(
            status, sent_now, run.parent_run_id is not None, self._leaves_queues
        )
        if action == "leave":
            return
        store: Store = self._runtime.store
        if action == "retry_failed":
            # Tried once more on its own (item 3251): the queue moves on as that run ends, by the same rule.
            # One whose model's service is spent goes on elsewhere (item 4365).
            retried: bool = await self._go_on_elsewhere(run) or await self._retry_transient(run)
            action = after_failed_retry(retried, False if retried else await self._failed_moves_queue(run))
        if action in ("drain_sent_now", "drain_done", "drain_failed"):
            # A crash held the queue until this continuation ended. An owner hold stays until the owner resumes it:
            # the drain claims nothing while the queue is held. A run stopped for a message sent now
            # (:meth:`send_queued_now`) starts that message, and releases nothing.
            if action != "drain_sent_now" and run.source == RESUME_SOURCE:
                await store.release_hold(run.thread_id, "crash")
            await self._drain(run.thread_id, run.id, following=run.id)
            if action == "drain_done":
                await self._tell_ended_commands(run.thread_id)
                await self._tell_helper_reports(run.thread_id)
        elif action == "hold_if_queued" and await store.list_queued(run.thread_id):
            await store.hold_queue(run.thread_id)
            await self._queue_changed(run.thread_id, None, None, None)
        # This end has decided its queue, so freeing a task's wait may go on, this thread's own included (item 3454).
        self._ends_to_follow.pop(run.id, None)
        if several_chat_tasks(self._runtime.config.agent.chat_tasks):
            await self._free_tasks(run.thread_id)

    async def _failed_moves_queue(self, run: RunRecord) -> bool:
        """Whether the failed ``run`` starts its chat's next queued message (item 3129,
        :func:`~dotagent.store.endings.queue_moves_on`), read from the end as stored: the record handed to
        :meth:`_follow_queue` may predate the end, and a plan limit is told by the kind of the error its
        ``run_finished`` event holds, not by its ending."""
        store: Store = self._runtime.store
        ended: RunRecord = await store.get_run(run.id)
        finished: EventRecord | None = await store.last_event(run.id, "run_finished")
        error: JsonValue = None if finished is None else finished.data.get("error")
        return failed_moves_queue(ended.status, ended.result, ended.end_reason, error)

    async def _go_on_elsewhere(self, run: RunRecord) -> bool:
        """Go on with ``run``, which ended as its model's service had nothing left to answer with, as a run on the
        standby that works in its own program (item 4365, :func:`dotagent.agent.standby_programs.next_program`).
        Unlike a try of the same model it redoes nothing: the new run is handed the steps that were done, so what the
        run wrote does not hold it back. A cut call that may have sent something does (:func:`held_back`), and so do
        ``[agent] resume = "off"`` and the owner's ✋. Whether it went on; a start that fails leaves the end as it
        stands, for the owner."""
        if self._stopping:
            return False
        store: Store = self._runtime.store
        try:
            spent: str | None = spent_of(await store.last_event(run.id, "run_finished"))
            if spent is None:
                return False
            old: RunRecord = await store.get_run(run.id)
            if not can_resume(old, await self._newest_run_id(old.thread_id)) or await held_by_owner(store, old.id):
                return False
            ref: ModelRef | None = await next_program(self._runtime, old, self._resume_mode)
            if ref is None:
                return False
            calls: tuple[InterruptedCall, ...] = await interrupted_calls(self._runtime, old)
            if any(held_back(call) for call in (*calls, *await helpers_cut_calls(self._runtime, old))):
                return False
            moved: RunRecord = await self._go_on(old, calls, True, await self._choices_on(old, ref))
        except DotError as exc:
            log.warning("standby_program_not_started", run_id=run.id, error=exc.message, context=exc.context)
            return False
        await self._runtime.bus.emit(
            moved.id, MODEL_SWITCHED_EVENT, {"from": old.model, "to": ref.label, "reason": spent, "step": 1}, True
        )
        log.info("standby_program_started", run_id=moved.id, from_run_id=old.id, model=ref.label, reason=spent)
        return True

    async def _retry_transient(self, run: RunRecord) -> bool:
        """Try ``run`` once more on its own when its end is one a try helps (item 3251,
        :func:`dotagent.agent.resume.retries_on_transient_end`): a passing error of the model service (a provider
        error, a timeout) ended a run of the owner's that had done nothing but read, so the resumed run redoes
        nothing with a side effect. Not while the daemon stops, and not with ``[agent] resume = "off"``, which
        leaves every run Dot would go on with by itself to the owner. Whether the try started; one that cannot
        start (the chat went on, its model cannot answer) is logged and the end stands for the owner, as now."""
        if not transient_retry_enabled(self._stopping, self._resume_mode, run.source):
            return False
        store: Store = self._runtime.store
        try:
            ended_run: RunRecord = await store.get_run(run.id)
            finished: EventRecord | None = await store.last_event(run.id, "run_finished")
            error: JsonValue = None if finished is None else finished.data.get("error")
            kind: Literal["passing"] | None = transient_retry_kind(error)
            if not retries_on_transient_end(
                ended_run,
                await self._newest_run_id(run.thread_id),
                kind,
                await store.result_steps(run.id),
                len(await store.open_calls(run.id)),
            ):
                return False
            if await held_by_owner(store, run.id):
                return False  # Held by the owner's ✋ when it ended (item 4288): no try of its own.
            retried: RunRecord = await self._resume(ended_run, await interrupted_calls(self._runtime, ended_run), True)
        except DotError as exc:
            log.warning("transient_retry_not_started", run_id=run.id, error=exc.message, context=exc.context)
            return False
        log.info("transient_retry_started", run_id=retried.id, from_run_id=run.id)
        return True

    @_enters
    async def _drain(self, thread_id: str, after_run_id: str | None, following: str | None = None) -> None:
        """Start the first message of a chat's queue as the chat's next run, unless the queue is held or a run of any
        process works on the chat; ``after_run_id`` is the run it follows, the chat's newest (``None`` for a chat with
        none left), so that a page showing that run follows the chat to the new one. An end of the chat recorded but
        not followed yet decides its queue first (:meth:`_free_tasks`, item 3454), so nothing drains here while one
        waits, but the following of that end itself (``following`` is its run, item 3530) and the owner's press,
        which follows the newest end itself. The message is claimed in the store before its run starts
        (:meth:`Store.claim_queued`), so it starts once whichever process moves the queue, and is not edited, taken
        out or steered meanwhile; it leaves the queue once its run has started. A message that cannot start holds
        the queue, and the pages are told why. A cancellation waits for the claim to end (:func:`uncancelled`): a claim
        left open would keep the chat's queue from moving."""
        async with self._draining:
            if drain_blocked(
                self._stopping,
                thread_id in self._claimed,
                self._active_on(thread_id) is not None,
                self._ending_on(thread_id),
                another_end_waits(thread_id, following, self._ends_to_follow),
            ):
                return
            run: RunRecord | None = await uncancelled(self._start_next(thread_id))
        if run is not None:
            await self._queue_changed(thread_id, run.id, after_run_id, None)

    async def _start_next(self, thread_id: str) -> RunRecord | None:
        """Claim the first message of the chat's queue (:meth:`Store.claim_queued`), start it as the chat's next run
        and end the claim: the message leaves the queue, or, when it could not start, stays first in a held queue, and
        the pages are told why. A claim of the chat the store refused to end before is ended first. Returns the run
        started, if any."""
        store: Store = self._runtime.store
        left: Callable[[str], Awaitable[None]] | None = self._left_claims.get(thread_id)
        if left is not None:
            await left(thread_id)
            del self._left_claims[thread_id]
        message: QueuedMessage | None = await store.claim_queued(thread_id, self._owner_id())
        if message is None:
            return None
        try:
            run: RunRecord = await self._start_queued(message)
        except Exception as exc:
            decision: ClaimEnd = claim_end(exc)
            await self._end_claim(store, thread_id, message.id, decision)
            if decision.handling == "reraise":
                raise
            return None
        await self._end_claim(store, thread_id, message.id, claim_end(None))
        # A typed message answers its chat's open cards only now, delivered to a run (item 2697): a card closed when the
        # message was queued stayed answered though the message was deleted or moved before any run saw it.
        await self._delivered_from_queue(message)
        return run

    async def _end_claim(self, store: Store, thread_id: str, message_id: str, decision: ClaimEnd) -> None:
        """Write the selected ending, retaining a refused write's exact callback for the next drain."""
        notice: DotError | None = decision.notice
        if notice is not None:
            log.warning(
                "queued_message_not_started",
                thread_id=thread_id,
                message_id=message_id,
                error=notice.message,
                context=notice.context,
            )
        match decision.write:
            case "drop":
                end = store.drop_claimed
            case "release":
                end = store.release_claimed
            case "hold":
                end = store.hold_claimed
        try:
            await end(thread_id)
        except (DotError, sqlite3.Error) as exc:
            log.error(
                "queue_claim_not_ended",
                thread_id=thread_id,
                error=str(exc),
                error_type=type(exc).__name__,
                context=exc.context if isinstance(exc, DotError) else {},
            )
            self._left_claims[thread_id] = end
        if notice is not None:
            await self._queue_changed(thread_id, None, None, notice.message)

    async def _start_queued(self, message: QueuedMessage) -> RunRecord:
        """Start a queued message as its chat's next run, with the choices and the files it was sent with; the answer
        to a question card (item 1984) as the continuation of the run that asked."""
        if message.answers is not None:
            return await self._start_answer(message, message.answers)
        files: tuple[StoredAttachment, ...] = await load_attachments(self._runtime.workspace, message.attachments)
        if message.carried_from is not None:
            # Words the main model sent to this task (item 2012): carried, so that they clear nothing.
            run, _ = await self._launch(
                message.text,
                message.mode,
                message.model,
                message.thread_id,
                message.source,
                None,
                message.effort,
                message.speed,
                message.approvals,
                goal_mode_asked(message.text, message.mode, message.goal_mode),
                RunOpening(
                    text=message.text,
                    files=files,
                    resumed=None,
                    once=None,
                    carried=(message.carried_from,),
                    picks=NO_PICKS,
                    owner_words=message_words(message.text, message.source),
                    mode_audit=message.mode_audit,
                ),
                None,
            )
            return run
        return await self._start_in_chat(
            message.thread_id,
            message.text,
            files,
            message.mode,
            message.model,
            message.effort,
            message.speed,
            message.once,
            message.approvals,
            message.goal_mode,
            message.picks,
            message.agent_id,
            message.source,
            message.follow_up,
            mode_audit=message.mode_audit,
            on_call=message.id in self._said_on_calls and message.agent_id is None,
        )

    async def _start_in_chat(
        self,
        thread_id: str,
        text: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        once: OneMessage | None,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        picks: RunPicks,
        agent_id: str | None,
        source: str,
        follow_up: FollowUpOf | None = None,
        *,
        mode_audit: ModeAudit | None = None,
        on_call: bool = False,
    ) -> RunRecord:
        """Start ``text`` as the next run of a chat, as its agent's run when the chat has one; the follow-up of a
        reaction (``follow_up``, item 586) starts with its context and the files it was sent with
        (:meth:`_start_follow_up`)."""
        if follow_up is not None:
            return await self._start_follow_up(
                thread_id,
                text,
                files,
                mode,
                model,
                effort,
                speed,
                approvals,
                goal_mode,
                agent_id,
                source,
                follow_up,
                mode_audit=mode_audit,
            )
        # A scheduled run is not handed a second note (handoff_of). A follow-up of a reaction
        # keeps its own context. The owner's next message after a blocked, failed or cut-off run gets the same note a
        # resume does, in front of their words, which stay the goal.
        continued: tuple[str, Resumption | None, str] | None = await self._continuation(thread_id)
        model_text: str | None = None if continued is None else f"{continued[0]}\n\n{text}"
        resumed: Resumption | None = None if continued is None else continued[1]
        handed_from: str | None = None if continued is None else continued[2]
        if on_call:
            # The chat keeps what was chosen for it, not how its call answers: its helpers and its next message read it.
            asked: ChatChoices = ChatChoices(
                mode=first_chat_mode(mode, mode_audit),
                model=model if model is not None else self.main_model(),
                effort=effort,
                speed=speed,
                approvals=approvals,
                goal_mode=goal_mode,
            )
            await self._runtime.store.keep_first_chat_choices(thread_id, asked)
            # Research stays read-only, whoever asks.
            mode, goal_mode = mode if mode == "research" else "chat", False
            effort = await self._call_effort(model, effort)
        if agent_id is not None:
            agent: AgentRecord = await self._runtime.store.get_agent(agent_id)
            return await self.start_for_agent(
                agent,
                text,
                mode,
                model,
                thread_id,
                source,
                effort,
                speed,
                once,
                approvals,
                goal_mode,
                files,
                picks,
                model_text=model_text,
                resumed=resumed,
                handed_from=handed_from,
                mode_audit=mode_audit,
            )
        return await self.start_picked(
            text,
            mode,
            model,
            thread_id,
            source,
            None,
            effort,
            speed,
            once,
            approvals,
            goal_mode,
            files,
            picks,
            owner_words=message_words(text, source),
            mode_audit=mode_audit,
            model_text=model_text,
            resumed=resumed,
            handed_from=handed_from,
            on_call=on_call,
        )

    @_enters
    async def follow_up_reaction(self, thread_id: str, goal: str, follow_up: FollowUpOf) -> FollowedUp:
        """Follow up a reaction of the owner (item 586) in the chat ``thread_id``: ``goal`` is the owner's own message,
        which starts as the chat's next run with the choices the chat kept, as a message typed in the composer would; or
        it waits in the chat's queue behind the run at work. The run it starts reads ``follow_up``'s context under the
        goal, and starts as untrusted as the run of the message, or the chat's last, ended (:meth:`_carried_by`): a
        reaction is too small a word to vouch for what a run read. A chat that a rewind emptied and the thread of a
        delegated run take none (``RunConflict``)."""
        store: Store = self._runtime.store
        runs: list[RunRecord] = await store.list_runs(1, thread_id)
        if not runs:
            raise RunConflict("a chat that a rewind emptied takes no follow-up", {"thread_id": thread_id})
        newest: RunRecord = runs[0]
        if newest.parent_run_id is not None:
            raise RunConflict(
                "the thread of a delegated run takes no follow-up of a reaction",
                {"thread_id": thread_id, "run_id": newest.id},
            )
        choices: ChatChoices = await self._choices_of(thread_id, newest)
        info: ModelInfo = await self._runtime.router.model_info(
            parse_model_ref(choices.model if choices.model is not None else self.main_model())
        )
        # A kept level the model does not offer is not asked for, as the composer does not ask it (item 116).
        effort: Effort | None = choices.effort if choices.effort is not None and _offers(info, choices.effort) else None
        mode, mode_audit = resolve_mode_with_reason(choices.mode, goal)
        # A chat has no goal mode: the choice is kept for a task or research message.
        goal_mode: bool | None = None if mode == "chat" else choices.goal_mode
        working: bool = (
            self._active_on(thread_id) is not None or thread_id in self._claimed or newest.status in WORKING_STATUSES
        )
        if not working:
            try:
                run: RunRecord = await self._start_in_chat(
                    thread_id,
                    goal,
                    (),
                    mode,
                    choices.model,
                    effort,
                    choices.speed,
                    None,
                    choices.approvals,
                    goal_mode,
                    NO_PICKS,
                    newest.agent_id,
                    UI_SOURCE,
                    follow_up,
                    mode_audit=mode_audit,
                )
            except StartStopped:
                raise
            except RunConflict:
                # A run started on the chat since its newest was read (a message typed in its page): queued behind it.
                log.info("reaction_follow_up_queued_after_a_race", thread_id=thread_id, run_id=follow_up.run_id)
            else:
                return FollowedUp(run=run, queued=None)
        queued: QueuedMessage = await self.queue(
            thread_id,
            goal,
            (),
            mode,
            choices.model,
            effort,
            choices.speed,
            None,
            NO_PICKS,
            choices.approvals,
            goal_mode,
            newest.agent_id,
            UI_SOURCE,
            follow_up,
            mode_audit=mode_audit,
        )
        return FollowedUp(run=None, queued=queued)

    async def _start_follow_up(
        self,
        thread_id: str,
        goal: str,
        files: tuple[StoredAttachment, ...],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        agent_id: str | None,
        source: str,
        follow_up: FollowUpOf,
        *,
        mode_audit: ModeAudit | None = None,
    ) -> RunRecord:
        """Start the run of a reaction's follow-up as the chat's next, as :meth:`start_picked` starts a message of the
        owner's, or :meth:`start_for_agent` one for a chat of an agent (within the agent's bounds). ``goal`` is all the
        owner said, and the only part of it a reviewer takes as their instruction; the run's first message to the model
        holds the context under it, which is Dot's own earlier text, and the ``files`` the owner put on the message
        while it waited in the queue. The run starts as untrusted as the run of the message, or the chat's last,
        ended."""
        store: Store = self._runtime.store
        agent: AgentRecord | None = None if agent_id is None else await store.get_agent(agent_id)
        bounds: AgentBounds = (
            AgentBounds(model=model, effort=effort, approvals=approvals)
            if agent is None
            else agent_bounds(agent, model, effort, approvals)
        )
        ref: ModelRef = parse_model_ref(bounds.model if bounds.model is not None else self.main_model())
        _check_speed(ref, speed)
        if bounds.effort is not None:
            await self._check_effort(ref, bounds.effort)
        opening: RunOpening = RunOpening(
            text=f"{goal}\n\n{follow_up.context}",
            files=files,
            resumed=None,
            once=None,
            carried=await self._carried_by(thread_id, follow_up),
            picks=NO_PICKS,
            owner_words=typed_words(goal),
            mode_audit=mode_audit,
            # Dot's words for the reaction, with nothing of the owner's: the conversation draws no message for the run
            # (item 844). A follow-up edited in the queue, or given a file there, is the owner's message.
            follows=(
                follow_up.reaction
                if not files and goal == follow_up_goal(follow_up.reaction, follow_up.message == ANSWER_MESSAGE)
                else None
            ),
        )
        run, _ = await self._launch(
            goal,
            mode,
            bounds.model,
            thread_id,
            source,
            None,
            bounds.effort,
            speed,
            bounds.approvals,
            goal_mode_asked(goal, mode, goal_mode),
            opening,
            agent_id,
        )
        await self._after_delivery(
            store.link_follow_up(follow_up.run_id, follow_up.message, follow_up.reaction, run.id), thread_id, run.id
        )
        log.info("reaction_follow_up_started", run_id=run.id, reaction_run_id=follow_up.run_id, thread_id=thread_id)
        return run

    async def _carried_by(self, thread_id: str, follow_up: FollowUpOf) -> tuple[str, ...]:
        """The runs a reaction's follow-up takes its mark of untrusted content from: the run of the message and the
        chat's newest, the one that just ended when the follow-up waited in the queue."""
        newest: str | None = await self._newest_run_id(thread_id)
        return tuple(dict.fromkeys(run_id for run_id in (follow_up.run_id, newest) if run_id is not None))

    async def _queue_changed(
        self, thread_id: str, started_run_id: str | None, after_run_id: str | None, error: str | None
    ) -> None:
        """Tell the pages that a chat's queue changed, as a live event of its newest run: the run its next message
        started and the run that ended before it, or why that message could not start. A chat that a rewind emptied has
        no page to tell."""
        newest_run_id: str | None = await self._newest_run_id(thread_id)
        if newest_run_id is None:
            return
        await self._runtime.bus.emit(
            newest_run_id,
            QUEUE_CHANGED_EVENT,
            {"thread_id": thread_id, "started_run_id": started_run_id, "after_run_id": after_run_id, "error": error},
            False,
        )

    async def sessions_changed(self, thread_id: str) -> None:
        """Tell the pages that a chat's terminal sessions changed (item 229), as a live event of its newest run; a chat
        that a rewind emptied has no page to tell. The sessions live in this process: the chat's revision is moved here
        (item 1686), as the store's triggers move it for what it keeps."""
        await self._runtime.store.bump_thread_revision(thread_id)
        newest_run_id: str | None = await self._newest_run_id(thread_id)
        if newest_run_id is not None:
            await self._runtime.bus.emit(newest_run_id, TERMINALS_CHANGED_EVENT, {"thread_id": thread_id}, False)

    async def command_ended(self, thread_id: str, session: TerminalSession) -> None:
        """A command in the background of a chat ended by itself (item 229). The run at work on the chat is told at its
        next step, in a system note (the loop takes the end from :meth:`Terminals.take_ended`); when none works there,
        :meth:`_tell_ended_commands` starts one. Nothing is ever put in the chat's queue."""
        if session.exit_status is None:
            raise ValueError(f"the command of session {session.id} has not ended")
        await self._tell_ended_commands(thread_id)

    async def _wake_guarded(self, thread_id: str, newest: RunRecord) -> bool:
        """Whether a wake in ``thread_id`` waits: its queue holds or waits, or its newest run is held (4288)."""
        store: Store = self._runtime.store
        return (
            await store.queue_held(thread_id)
            or bool(await store.list_queued(thread_id))
            or await held_by_owner(store, newest.id)
        )

    @_enters
    async def _tell_ended_commands(self, thread_id: str) -> None:
        """Start the run that tells a chat that its commands in the background ended, with the chat's choices and agent
        and the source :data:`BACKGROUND_SOURCE`: its goal says what Dot saw and nothing the commands printed
        (:func:`ended_notices`). It starts only when no run works on the chat, in any process, nothing waits in its
        queue and the queue is not held; any other chat is told by its next run, at its first step (the run at work, a
        queued message that starts, a message of the owner after a stop), and the queue is never touched. A chat whose
        newest run did not end done (the owner stopped it, or it failed) is told by the next run of the chat, and none
        starts while the emergency stop is engaged (item 553): what the owner
        stopped is not started again by a command that ends. A chat that a rewind emptied (item 282) is not told: the
        turn that started the command is gone from it. A run that another start of the chat beat to it leaves the news
        to that run. The pages hear that the run started as they hear of a queued message's
        (:meth:`_queue_changed`)."""
        if self._stopping or self._leaves_queues or not self._runtime.terminals.has_untold_ends(thread_id):
            return
        if await asyncio.to_thread(failsafe_path().exists):
            return
        store: Store = self._runtime.store
        async with self._draining:
            if thread_id in self._claimed or self._active_on(thread_id) is not None or self._ending_on(thread_id):
                return
            runs: list[RunRecord] = await store.list_runs(1, thread_id)
            if not runs:
                log.warning("background_command_ended_in_emptied_chat", thread_id=thread_id)
                return
            newest: RunRecord = runs[0]
            if newest.status in WORKING_STATUSES or newest.parent_run_id is not None:
                return
            # Only the end of a run that ended done starts it: a failed end starts a queued message (item 3129),
            # not this news.
            if newest.status != "done":
                return
            if await self._wake_guarded(thread_id, newest):
                return
            choices: ChatChoices = await self._choices_of(thread_id, newest)
            # A kept level the model does not offer is not asked for, as the composer does not ask it (item 116).
            info: ModelInfo = await self._runtime.router.model_info(
                parse_model_ref(choices.model if choices.model is not None else self.main_model())
            )
            effort: Effort | None = (
                choices.effort if choices.effort is not None and _offers(info, choices.effort) else None
            )
            # Taken last, so that a session a run read and closed meanwhile is no longer there.
            ended: list[TerminalSession] = self._runtime.terminals.take_ended(thread_id)
            if not ended:
                return
            try:
                run: RunRecord = await self._start_in_chat(
                    thread_id,
                    ended_notices(ended),
                    (),
                    resolved_mode(choices.mode, ended_notices(ended)),
                    choices.model,
                    effort,
                    choices.speed,
                    None,
                    choices.approvals,
                    choices.goal_mode,
                    NO_PICKS,
                    newest.agent_id,
                    BACKGROUND_SOURCE,
                )
            except RunConflict as exc:
                self._runtime.terminals.put_back_ended(ended)
                log.info("background_end_left_to_the_run_that_started", thread_id=thread_id, error=exc.message)
                return
            except BaseException:
                self._runtime.terminals.put_back_ended(ended)
                raise
        await self._queue_changed(thread_id, run.id, newest.id, None)

    @_enters
    async def wake_lead(
        self, thread_id: str, goal: str, note: str, tainted: bool, carried: tuple[str, ...]
    ) -> RunRecord | None:
        """Start the run that goes on with the lead's chat ``thread_id`` when a work order it gave came back while no
        run of the chat worked (item 1075: a lead on the owner's Claude plan ended its turn as it gave the order, and
        the chat stopped there, the agent's answer told to nobody). Its ``goal`` is Dot's note
        (:data:`WORK_ORDER_SOURCE`, none of the owner's words), and it reads ``note`` first, the agent's answer; it
        starts untrusted when ``tainted``, and goes on from the ``carried`` runs, as a run that reads their words does.
        It starts as the chat's next message would, with its choices and agent, under the guards of a command that ended
        in the background (:meth:`_tell_ended_commands`): not while a run works on the chat or ends there, or its queue
        holds or waits, or after the chat's newest run did not end done (a stop or a failure waits for the owner), or
        under the emergency stop; ``None`` then, and the lead finds the order with ``work_orders``."""
        if self._stopping or self._leaves_queues:
            return None
        if await asyncio.to_thread(failsafe_path().exists):
            return None
        store: Store = self._runtime.store
        async with self._draining:
            if thread_id in self._claimed or self._active_on(thread_id) is not None or self._ending_on(thread_id):
                return None
            runs: list[RunRecord] = await store.list_runs(1, thread_id)
            if not runs:
                return None
            newest: RunRecord = runs[0]
            if newest.status != "done" or newest.parent_run_id is not None:
                return None
            if await self._wake_guarded(thread_id, newest):
                return None
            choices: ChatChoices = await self._choices_of(thread_id, newest)
            info: ModelInfo = await self._runtime.router.model_info(
                parse_model_ref(choices.model if choices.model is not None else self.main_model())
            )
            effort: Effort | None = (
                choices.effort if choices.effort is not None and _offers(info, choices.effort) else None
            )
            # A chat kept in chat mode has no tool to judge the order with.
            mode: RunMode = resolved_mode(choices.mode, note)
            # It goes on from the chat's newest run too: a lead that read a stranger's words after it gave the order
            # left them in the chat, which this run reads (the pre-push review).
            opening: RunOpening = RunOpening(
                text=note,
                files=(),
                resumed=None,
                once=None,
                carried=(*carried, newest.id),
                picks=NO_PICKS,
                owner_words=(),
                tainted=tainted,
                # The answer of an agent is a hand-back: the lead's run is as far from the start of its chain as the
                # furthest run it reads (item 1741).
                hops=await self._hops_among((newest.id, *carried)),
                from_run_id=newest.id,
            )
            try:
                run, _ = await self._launch(
                    goal,
                    "task" if mode == "chat" else mode,
                    choices.model,
                    thread_id,
                    WORK_ORDER_SOURCE,
                    None,
                    effort,
                    choices.speed,
                    choices.approvals,
                    choices.goal_mode,
                    opening,
                    newest.agent_id,
                )
            except HopLimitReached as exc:
                # The chain of hand-offs is as long as the limit lets it be: the owner has a card, and the lead finds
                # the order with work_orders (item 1741).
                log.warning("work_order_lead_not_woken_by_the_hop_limit", thread_id=thread_id, error=exc.message)
                return None
            except RunConflict as exc:
                # A message of the owner's started the chat meanwhile: that run is told instead (WorkDesk._tell_lead).
                log.info("work_order_left_to_the_run_that_started", thread_id=thread_id, error=exc.message)
                return None
        await self._queue_changed(thread_id, run.id, newest.id, None)
        log.info("work_order_lead_woken", thread_id=thread_id, run_id=run.id)
        return run

    async def _choices_of(self, thread_id: str, newest: RunRecord) -> ChatChoices:
        """What the chat's next message asks for: the choices its composer kept, or, for a chat that kept none, those of
        its newest run (the main model after a command schedule's firing, :func:`model_to_go_on_with`)."""
        kept: ChatChoices | None = await self._runtime.store.chat_choices(thread_id)
        if kept is not None:
            return kept
        return ChatChoices(
            mode=newest.mode,
            model=model_to_go_on_with(newest.model),
            effort=newest.effort,
            speed=newest.speed,
            approvals=newest.approvals,
            goal_mode=newest.goal_mode,
        )

    async def _keep_unread_task_results(self, run: RunRecord, unread: Sequence[UserInput]) -> None:
        """Keep each task's result that reached the run ``run`` too late for it to read (item 2759: it was handed while
        the run's end was checked) for the next run of its chat, as a result handed while no run worked there is, and
        say so on the task's run with a newer :data:`TASK_RESULT_SENT_EVENT` that names no reader. One the store refuses
        is logged with its task, and the others go on."""
        for sent in unread:
            mark: TaskResultMark | None = sent.task_result
            if mark is None:
                continue
            try:
                await keep_untold(
                    self._runtime.store,
                    UntoldTaskResult(task_run_id=mark.task_run_id, chat_id=run.thread_id, handed_by=mark.handed_by),
                )
                await self._runtime.bus.emit(
                    mark.task_run_id,
                    TASK_RESULT_SENT_EVENT,
                    {"chat_id": run.thread_id, "handed_by": mark.handed_by, "reached_run_id": None},
                    True,
                )
                log.info("task_result_kept_after_end", run_id=run.id, task_run_id=mark.task_run_id)
            except DotError:
                log.exception("task_result_not_kept", run_id=run.id, task_run_id=mark.task_run_id)

    async def _keep_answers(self, run: RunRecord, status: RunStatus, unread: Sequence[UserInput]) -> None:
        """Keep what reached a run too late for it to read, the run ending with ``status``: the answers to questions
        (or to steps kept for the owner), the messages of the owner's own, and what Dot had for it: helpers' reports
        (:meth:`_settle_reports`), tasks' results and notes (:meth:`_keep_unread_notes`). Other messages it did not
        read, a note about a reaction, are dropped; the run page marks them as not read.

        A run that ended done hands each such answer to its chat's queue as the answer to its card
        (:meth:`_queue_late_answer`), and each message of the owner's as a message of its chat's queue
        (:meth:`_queue_late_message`); the queue, which moves on once this end is recorded, starts the continuation of
        the task that asked with it, as an answer given after the run ended does (:meth:`_carry_on`), and the owner's
        next message after the run. Item 2463, the owner's report of 2026-12-02: a run left a question as it finished,
        they answered it while the run's goal was being checked, and the answer reached the inbox of a run that read
        nothing more; it was kept as a message nobody read, and the work never went on. Item 2737: a steer that
        reached a run while its end was checked, after the loop's last look at its inbox, was accepted and then
        dropped.

        A run that was stopped, failed or was blocked keeps the answers in its thread, as the user's messages, so the
        next run on the thread finds them there; the messages of the owner's wait in its chat's queue, which that end
        then starts or holds (item 3129). An answer of the owner clears the run's taint as it ended,
        and Dot's words vouch for nothing (item 482).

        Each message has its own try: one the store refuses is logged with what it was, and the next message, and the
        end's own recording, go on. A task's result the run did not read (item 2759) waits for the chat's next run,
        whatever the end (:meth:`_keep_unread_task_results`)."""
        await self._keep_unread_task_results(run, unread)
        await self._settle_reports(run, status, unread)
        if status == "done":
            for sent in unread:
                try:
                    if sent.question_id is not None:
                        await self._queue_late_answer(sent.question_id, sent)
                    elif sent.owners_own():
                        await self._queue_late_message(run, sent)
                except DotError:
                    _log_late_message_not_kept(run, sent)
        else:
            tainted: bool = await self._ended_tainted(run.id)
            for sent in unread:
                if sent.question_id is not None:
                    await self._keep_in_thread(run, sent, tainted)
                    tainted = tainted and not sent.vouches
                elif sent.owners_own():
                    try:
                        await self._queue_late_message(run, sent)
                    except DotError:
                        _log_late_message_not_kept(run, sent)
        # Last, so that what a note marks is not cleared by an answer kept before it.
        await self._keep_unread_notes(run, unread)

    async def _keep_unread_notes(self, run: RunRecord, unread: Sequence[UserInput]) -> None:
        """Keep each note of Dot's from another run (a chat's, a work order's, a group member's) that ``run`` never
        read in its thread, where the chat's next run reads it, and mark the run as reading it would have. A helper's
        report and a task's result are kept to be told instead, and a note that a helper works on is dropped: that
        helper ended with the run (:meth:`_stop_untold`)."""
        notes: list[UserInput] = [
            sent
            for sent in unread
            if sent.of_dot and sent.helper_run_id is None and sent.task_result is None and sent.works_on is None
        ]
        if not notes:
            return
        tainted: bool = await self._ended_tainted(run.id)
        for sent in notes:
            tainted = tainted or sent.taints
            await self._keep_in_thread(run, sent, tainted)

    async def _keep_in_thread(self, run: RunRecord, sent: UserInput, tainted: bool) -> None:
        """Keep what reached ``run`` too late in its thread, as a message the chat's next run reads, and tell the pages
        of the steer (item 482). Each step has its own try (item 2737): an event the store refuses is logged, and the
        message is in the thread all the same, as the next one is kept. Its files are in it (item 4423), pictures as
        they are: no model is asked here to describe them, and a run whose model sees none leaves them out. Files that
        cannot be read are logged, and the words are kept without them."""
        kept: Message
        try:
            kept = await message_with_attachments(self._runtime, run.thread_id, run.id, sent.text, sent.files, True)
        except (DotError, OSError):
            log.exception("late_files_not_kept", run_id=run.id, approval_id=sent.question_id)
            kept = user_message(sent.text, ())
        try:
            await self._runtime.store.append_messages(run.thread_id, [kept])
        except DotError:
            _log_late_message_not_kept(run, sent)
            return
        try:
            await self._runtime.bus.emit(run.id, "steer", steer_event(sent, tainted), True)
        except DotError:
            log.exception("late_input_event_not_sent", run_id=run.id, approval_id=sent.question_id)
        log.warning("late_input_kept_in_thread", run_id=run.id, approval_id=sent.question_id, of_dot=sent.of_dot)

    async def _queue_late_message(self, run: RunRecord, sent: UserInput) -> None:
        """Put a message of the owner's that reached ``run`` too late for it to read at the end of its chat's queue
        (item 2737): it starts after a run that ended done or failed, and waits in the held queue after an end that
        holds it (item 3129). It keeps the source it was sent from (a spoken one still asks for the owner's tap, item
        2652) and, for a reaction's queued follow-up the owner sent on, what it follows up. A message sent on
        from the queue keeps the choices it was queued with (item 4326). Another's are the run's, but for its level: the
        run's is the one it ran at, which a model without levels gave by default and would refuse as a choice, so the
        message starts at the model's own. A delegated run's thread is no chat and takes no queue:
        the owner is told that their message to a helper was not read (:meth:`_tell_not_read`). Nothing here asks the
        router or a provider: one that fails must not lose the message nor keep the end from being recorded."""
        text: str | None = late_message_text(run.parent_run_id, sent.owner_text, sent.text)
        if text is None:
            await self._tell_not_read(run, sent)
            return
        if sent.pending_steer is not None:
            waiting = await self._runtime.store.queue_pending_steer(sent.pending_steer, run.thread_id)
        else:
            waiting = await self._runtime.store.add_queued(
                run.thread_id,
                text,
                [file.id for file in sent.files],
                run.mode,
                run.model,
                None,
                run.speed,
                None,
                NO_PICKS,
                run.approvals,
                run.goal_mode,
                run.agent_id,
                sent.source,
                sent.follow_up,
            )
        if sent.source == VOICE_SOURCE and run.id in self._said_on_calls:
            self._said_on_calls.add(waiting.id)
        await self._queue_changed(run.thread_id, None, None, None)
        log.warning(
            "late_message_queued",
            run_id=run.id,
            thread_id=run.thread_id,
            message_id=waiting.id,
            source=sent.source,
        )

    async def _tell_not_read(self, run: RunRecord, sent: UserInput) -> None:
        """The words of the owner's that reached the helper ``run`` too late for it to read (item 4085): kept on its
        run as a line of Dot's, which no run reads as a message, and told to the owner once, with the way to that run
        and with the secrets Dot holds masked. They are sent to no run, and nothing is started with them. The tell is
        live only: one made as the daemon stops may not arrive."""
        words: str = sent.owner_text if sent.owner_text != "" else sent.text
        if sent.files:
            count: str = "1 file" if len(sent.files) == 1 else f"{len(sent.files)} files"
            words = f"{words}\n(with {count} you attached, which it did not read either)"
        said: str = (
            "Your message to this helper was not read: the helper had ended. It was sent to nothing else. "
            f"You wrote:\n{words}"
        )
        note: UserInput = sent.model_copy(
            update={"text": said, "owner_text": "", "vouches": False, "of_dot": True, "said": ""}
        )
        log.warning("late_message_not_read", run_id=run.id, source=sent.source)
        try:
            await self._runtime.bus.emit(run.id, "steer", steer_event(note, await self._ended_tainted(run.id)), True)
        except (DotError, sqlite3.Error, OSError):
            # The owner is still told, with the words.
            log.exception("late_message_not_marked", run_id=run.id)
        await tell_owner(
            self._runtime.bus,
            NOT_READ_TITLE,
            _end_words(words, "", None, await _held_at_end(run.id)).result,
            f"#/runs/{run.id}",
            "system",
            "",
        )

    async def _queue_late_answer(self, question_id: str, sent: UserInput) -> None:
        """Put the owner's answer ``sent`` to the card ``question_id``, which reached a run too late for it to read, in
        the queue of the chat of the task that asked, with the words and the source the owner answered with, which the
        input carries (the card may not hold them yet: :meth:`decide` records it after handing the answer over): the
        queue starts that task's continuation with it (:meth:`_start_answer`) once the run before it has ended. A card
        whose chat was deleted meanwhile is logged and left."""
        try:
            card: ApprovalRecord = await self._runtime.store.get_approval(question_id)
            asked: RunRecord = await self._asker_of(card)
        except NotFoundError:
            log.warning("late_answer_dropped", approval_id=question_id, reason="its card or run is gone")
            return
        waiting: QueuedMessage = await self._runtime.store.add_queued_answer(
            asked, card.id, sent.answer, sent.answered_by, [file.id for file in sent.files]
        )
        await self._queue_changed(asked.thread_id, None, None, None)
        log.warning("late_answer_queued", run_id=asked.id, approval_id=card.id, message_id=waiting.id)

    async def _trace_notes(self, run_id: str, answer: str) -> None:
        """Record which of the notes the run was handed its answer and the arguments of its calls echo (item 1715,
        :func:`dotagent.memory.echo.echoed_notes`), for later audits of what recall gives runs. A store that fails here
        is logged: the run's end is recorded already, and nothing waits on this trace."""
        store: Store = self._runtime.store
        try:
            handed: list[MemoryRecord] = await store.get_memories(sorted(await store.handed_memory_ids(run_id)))
            if not handed:
                return
            calls: list[EventRecord] = await store.events_of_kind(run_id, "tool_call", _TRACED_CALLS)
            said: str = "\n".join(
                [answer, *(json.dumps(event.data.get("args"), ensure_ascii=False) for event in calls)]
            )
            echoed: tuple[str, ...] = echoed_notes(handed, said)
            await store.mark_memory_echoes(run_id, echoed)
        except DotError as error:
            log.warning("notes_trace_failed", run_id=run_id, error=error.message, context=error.context)
            return
        log.info("notes_traced", run_id=run_id, handed=len(handed), echoed=len(echoed))
