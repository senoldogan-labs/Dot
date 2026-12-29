"""A run on the owner's Claude plan (item 1013). The run goes whole to Claude Code, the ``claude`` program the owner
installed and signed in to, started without a terminal (``claude -p``) in Dot's workspace, in the Claude Code session
of its chat, which the program keeps from run to run (``--resume``); what was said in the chat on other models since
the session last saw it comes with the run's first message, as a run on OpenCode's agent has it
(:mod:`dotagent.opencode.run`).

The model sees Dot's tools alone: the program runs with no built-in tool but its search of the door's tools (``--tools
ToolSearch``, item 1053: the tools' definitions stay out of the prompt until the model looks one up), no settings file
of the owner's, the project's or the workspace's (``--setting-sources ""``: no hook, no CLAUDE.md), no MCP server but
the door of Dot's bridge (``--strict-mcp-config``, :mod:`dotagent.opencode.bridge`), no slash command, and a permission
mode that refuses whatever the door and the search do not name (``dontAsk`` with ``--allowedTools
mcp__<door>,ToolSearch``). Its first line (``system``/``init``) says what the model has; a run whose model has anything
else ends failed at once
(:func:`dotagent.claude_code.stream.init_problem`). So does a run short of a tool it cannot do its job without
(:func:`tools_needed`: ``finish`` where its mode has it, ``notify`` for a goal that asks for a notification), whether
Dot's own list for it leaves the tool out (checked before the program starts) or the program's first line does not list
it (item 1400); the run's result says which tool and why. Each call of a tool of Dot's runs as a call of Dot's own loop
(:func:`dotagent.agent.handover.bridged_outcome`: the run's gate, the tool's time limit, the run's timeline under the
tool's own name). The door's secret is in a 0600 file of a private folder of the run, removed as it ends, never in the
program's arguments, which ``ps`` shows every process of the owner.

The program's environment is a session's (:func:`dotagent.claude_code.session.worker_env`: no API key, so the plan
is billed, no secret-named variable) without Dot's or git's own variables, with its updater, telemetry and error
reports off. Dot never reads Claude Code's credentials.

Dot shows what the model does as its own runs show theirs, but for its thinking (item 4400): its text as it comes, each
step with its tools, its tokens and the plan's window. The owner's messages go to the program on its input while it
works, and a stop of the run ends it. The run ends done with the model's answer at a result once the program has taken
in each message sent and answered it (a message taken after the turn's last step began waits for a turn of its own:
:func:`answered_all`), and failed when the session fails, when the plan's window is used up (with when it resets:
nothing moves the run to another model), when the program says nothing for ``[providers.claude_code] silence_s`` while
none of Dot's tools works for it, when its last reply was cut short, and when it goes on past the run's limits
(``run_max_minutes``, ``run_max_tokens``), which it is told of once. A run here is told Dot's own system prompt (item
1691) and handed the notes recalled at the start and the skills that fit its goal under its message, as Dot's own loop
hands them (item 1055), keeps Dot's plan (item 1693), and ends as Dot's own runs end (item 1694: the nudge to finish,
the plan's reminders, the goal check, the lessons, from Dot's record of its calls); not the playbooks offered or Dot's
masking and compaction (the research of 2026-11-18, item 1217): a chat's session that has grown long is started anew
instead as the next run starts (item 2474, :mod:`dotagent.claude_code.renew`), and a run whose session grows to
``[providers.claude_code] run_ceiling_tokens`` within it goes on in a new session between two steps (item 2634,
:meth:`_Cuts.move`)."""

import asyncio
import base64
import contextlib
import os
import re
import shutil
import signal
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Coroutine, Iterable, Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Literal

from dotagent.agent.attachments import (
    ATTACHMENTS_EVENT,
    StoredAttachment,
    Unread,
    UserInput,
    attachment_summary,
    message_with_attachments,
    return_unread,
    steer_event,
)
from dotagent.agent.continuity import RunLedger, new_ledger, with_actions
from dotagent.agent.dropped_finish import (
    DroppedFinish,
    after_work,
    dropped_by_message,
    dropped_outcome,
    ended_as,
    with_reply,
)
from dotagent.agent.executor import ToolOutcome
from dotagent.agent.goal_chain import goal_checker_for_run
from dotagent.agent.handover import (
    ChatCalls,
    ChatSession,
    SessionSummary,
    after_stop,
    agent_tools,
    bridged_outcome,
    door_tool,
    let_go,
    marked,
    placed,
    prompt_facts,
    read_chat,
    resumes_tainted,
    store_start,
    tool_context,
    withheld_out,
    write_chat,
)
from dotagent.agent.limits import (
    LIMIT_EVENT,
    LimitReached,
    RunLimits,
    limit_event_data,
    limit_reached,
    limit_result,
    limit_spent,
    limits_of,
)
from dotagent.agent.loop import (
    NO_TOOL_NOTE,
    AgentRun,
    PromptFacts,
    RunOutcome,
    SendBack,
    asked_owner_end,
    check_goal,
    close_delegated_steps,
    current_plan,
    emit_evidence_reminder,
    evidence_end,
    free_mode_line,
    handed_back_end,
    hands_back,
    opening_text,
    owners_words,
    plan_note,
    restating_of_run,
    run_prompt_inputs,
    run_skills,
    turn_skills,
    uncalled_finish,
    with_restated,
)
from dotagent.agent.owed import OwedCheck, emit_outcome_reminder, missing_of, outcome_note, waits_on_owner
from dotagent.agent.picks import PICKS_EVENT, owner_server_groups, picks_event_data
from dotagent.agent.plan import PLAN_EVENT, PlanPayload, open_steps, plan_event_data, plan_lines
from dotagent.agent.progress import stop_result
from dotagent.agent.prompt import PromptInputs, build_system_prompt
from dotagent.agent.reaction_words import HOLD_ENDED_EVENT, HOLD_EVENT, hold_lapsed_text
from dotagent.agent.restating import NOTHING_RESTATED, Restating
from dotagent.agent.resume import RESUMED_EVENT, resumed_event_data, steps_not_held_note
from dotagent.agent.review import GoalChecker
from dotagent.agent.scaffold import PROFILE_RUNS, Scaffold, scaffold_for
from dotagent.agent.streammask import STREAM_WINDOW_S, StreamMask, delta_event, said_in_harness
from dotagent.agent.verify import RunFacts, new_facts, open_act_lines, with_outcomes
from dotagent.claude_code.cut import (
    CONTINUED_EVENT,
    ProgramExit,
    continuation_note,
    continue_after_s,
    continued_event_data,
    ended_by_dot,
    exit_seen,
    mark_ended,
    note_cut,
    outward,
    resume_refused,
    run_refusal,
    why_not_continued,
)
from dotagent.claude_code.env import claude_env
from dotagent.claude_code.renew import (
    RENEWED_EVENT,
    Renewal,
    Teller,
    held_keys,
    move_due,
    move_seed,
    note_before_move,
    note_due,
    renew,
    renewal_due,
    seeded,
    session_size,
    shown_messages,
    teller,
    write_note_ahead,
)
from dotagent.claude_code.session import LimitWindow, read_error_tail, window_refused
from dotagent.claude_code.stream import (
    SEARCH_TOOL,
    BlockBegan,
    BlockKind,
    CallAnswered,
    ClaudeEvent,
    Delta,
    Init,
    LimitSeen,
    Result,
    StepBegan,
    StepClosed,
    StepFinished,
    Taken,
    init_problem,
    interrupt_line,
    limit_message,
    limit_resets,
    limit_said,
    listed_tools,
    read_line,
    refusal_said,
    signed_out_message,
    signed_out_said,
    tool_prefix,
    user_line,
)
from dotagent.config import AgentConfig, ClaudeCodeConfig
from dotagent.core.cancel import uncancelled
from dotagent.core.errors import (
    ClaudeCodeBroke,
    ClaudeCodeCut,
    ClaudeCodeError,
    ClaudeCodeMissing,
    ClaudeCodeRefused,
    ClaudeCodeRenewalFailed,
    ClaudePlanLimitError,
    FailSafeTriggered,
    RunCancelled,
    RunHoldLapsed,
)
from dotagent.core.first_word import PROVIDER_FIRST_TOKEN, mark_run
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.logs import get_logger
from dotagent.core.paths import claude_code_dir
from dotagent.core.text import mask_known, redact_known, truncate_middle
from dotagent.core.types import JsonObject
from dotagent.events import TOOL_PREPARATION_EVENT
from dotagent.llm.calls import CALL_EVENT, ModelCall, call_event_data
from dotagent.llm.claude_code import FAST_SETTINGS, ClaudeCodeProvider
from dotagent.llm.router import ModelRef, offers_fast_mode, parse_model_ref
from dotagent.llm.traits import effective_effort
from dotagent.llm.types import (
    ChatProvider,
    Effort,
    ImageData,
    Message,
    ModelInfo,
    Speed,
    StreamDelta,
    ToolCall,
    ToolSpec,
    assistant_message,
    tool_message,
    user_message,
)
from dotagent.opencode.bridge import Door, authorization, new_door
from dotagent.process_groups import forget_group, record_group
from dotagent.runtime import Runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.secrets import known_secrets
from dotagent.server import CLI_SOURCE, REVIEW_SOURCE
from dotagent.skills.types import Skill
from dotagent.store.db import Store
from dotagent.store.endings import PREFIX_CUT_SHORT, PREFIX_MODEL_REFUSED
from dotagent.store.models import NO_PICKS, EventRecord, RunMode, RunRecord
from dotagent.tools.base import PreparedCall, RegisteredTool, ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.delegate import DELEGATE_TOOL
from dotagent.tools.groups import CORE_GROUP, group_of
from dotagent.tools.meta import (
    FINISH_TOOL,
    NOTIFY_TOOL,
    UPDATE_PLAN_TOOL,
    FinishArgs,
)
from dotagent.tools.registry import ToolRegistry, tools_for_mode
from dotagent.tools.shell import kill_group
from dotagent.tools.team import MESSAGE_AGENT_TOOL
from dotagent.tools.terminal import terminal_specs_for_run

log = get_logger(__name__)

# A line of the stream may be long (a step that read a big page): the reader takes lines up to this size.
_LINE_LIMIT: int = 32 * 1024 * 1024
# How long the program has to end after its input closed, and after a SIGTERM, before its group is killed.
_EXIT_WAIT_S: float = 10.0
_TERM_GRACE_S: float = 5.0
# How often the watchdog looks at how long the program has been silent.
_WATCH_EVERY_S: float = 1.0
_THINKING_CHARS: int = 12_000
# How a reply that the run counts as cut short stopped (Dot's own loop counts one so, item 552).
_CUT_SHORT: frozenset[str] = frozenset({"max_tokens", "model_context_window_exceeded"})
# The steps that end after the model was told that the run's limit is reached before one that goes on ends the run.
_LIMIT_GRACE_STEPS: int = 2
# What stands under a message of the owner's that reaches a run at work (item 4313): the program tells its model that
# the user interrupted it, which reads as "drop that and do this".
_MEANWHILE: str = (
    "[system note] This came while you were at work. If a reply of yours was cut short for it, that was only so that "
    "you read it at once: nobody asked you to stop. Finish what you had begun as well, unless the message says "
    "otherwise."
)
# What a finish that stands says after its result (item 4393): the program then tells its model that the user
# interrupted it, which the chat's next message would be read after.
_ENDED_BY_DOT: str = "If your turn is cut off after this, Dot ended it; the user did not interrupt you."
_CUT_AMISS: str = "[system note] Your reply was cut short by mistake. Nobody asked you to stop: go on with it."
_NOT_BEGUN: str = (
    "Not run: a message of the owner's came first. Read it, then make this call again if it is still wanted."
)
_LIMIT_NOTE: str = (
    "[system note] The limit of this run is reached: it has used {spent}. Stop now, in this reply: write your final "
    "answer with what was reached (the numbers), what is missing and how to go on. Call no more tools: the run ends "
    "after this reply."
)
# How the model ends its turn's work: with finish where its mode has it (item 1076), else with its last reply (a chat).
_ENDS_WITH_FINISH: str = (
    "When the work is done, or cannot be done, call finish with your final answer (what the owner reads in the chat: "
    "what you did and what you found, with the evidence), success true only if the goal was achieved and verified, "
    "questions for the decisions only the owner can make (asked on one card, never listed in the answer) and "
    "needs_from_user for anything else only the owner can give; then end your turn without writing the answer again. "
    "For a closing message as described above, end with your short plain reply without calling finish."
)
_ENDS_WITH_REPLY: str = "When the work is done, write your answer as your last reply: it is what the owner reads."
_PRIVATE: int = 0o700
_SECRET_FILE: int = 0o600
# What the model is told after Dot's own system prompt (item 1691: the one Dot's own loop builds, whole): what this
# harness changes of it. The tools are Dot's through the door, the definitions of most are looked up (item 1053), Claude
# Code's own are off, and what Dot knows of the owner is in its memory and the workspace too (item 1055).
_HARNESS: str = (
    "# This run's harness\n"
    "This run works in Claude Code on the owner's Claude plan. Your tools are Dot's tools above, those of the MCP "
    "server {door} (mcp__{door}__<tool>). "
    # Item 1201: with only the names in the prompt (item 1053), runs called browser_find and search_files with a
    # `query` they had guessed, which neither takes.
    "The definitions of the ones you need most are in your prompt; look any other up with "
    + SEARCH_TOOL
    + " (select:mcp__{door}__<tool>, several at once with commas) before your first call of it, and call it with "
    "the parameters its definition names; never guess them. Claude Code's own tools, slash commands and skills are "
    "not available here; do not offer them (Dot's skills are, with the skill tool). Each call goes through Dot's "
    "rules and, where they say so, the owner's approval; a refused call says why, and you go on another way. {ending} "
    "Write every message, the short lines between tool calls too, in the language the owner writes in. Files you make "
    "go in Dot's workspace, {workspace}, unless the owner names another place.\n\n"
    # Item 1055: a run on the plan said it did not know what Dot's memory and its agents' files held.
    "What Dot knows of the owner and of their work is yours too: the lines about the owner above (one marked "
    "(you said) is the owner's own and outranks the others), the notes under their message, Dot's memory "
    "(memory_search, recall) and the files Dot and its agents wrote in the workspace (list_dir, read_file, "
    "search_files). Before you say you do not know something about the owner or their work, look it up there."
)


def chat_path(thread_id: str) -> Path:
    """Where the Claude Code session of the chat ``thread_id`` is kept."""
    return claude_code_dir() / "chats" / f"{thread_id}.json"


def forget_chat(thread_id: str) -> None:
    """Let the chat's Claude Code session go: a rewind took out of the chat what the session saw, so the chat's next
    run on Claude Code starts a new session, which hears the chat's history with its first message. Blocking."""
    chat_path(thread_id).unlink(missing_ok=True)


def door_tools(registry: ToolRegistry, run: RunRecord, bounded: frozenset[str] | None) -> ToolRegistry:
    """The tools of Dot's ``run`` gives the model: the :func:`door_tool` ones of its mode (finish among them since item
    1076, where its mode has it), of those only the ones
    ``bounded`` names when the run is an agent's whose tools are bounded (item 86)."""
    delegated: bool = run.parent_run_id is not None
    return ToolRegistry(
        tools={
            tool.spec.name: tool
            for tool in tools_for_mode(registry, run.mode)
            if door_tool(tool.spec.name, delegated) and (bounded is None or tool.spec.name in bounded)
        }
    )


# What makes a goal a request for a notification to the owner (item 1400), in the owner's three languages: "notify
# me", "send me a notification", "show me a notification", "use notify"; Turkish "bildirim gönder/at/yap/ver", "bana
# bildir"; Finnish "lähetä ilmoitus", "ilmoita minulle". A goal that only mentions one ("review the notification
# settings", "lue tämä ilmoitus"), names a thing that is none ("a notification email", "a notification badge") or
# refuses one ("do not send a notification", "älä lähetä ilmoitusta"; a Turkish refusal is the verb with a suffix,
# which the word's end leaves out) is none. "Remind me" is not here: a reminder may as well be the run's own answer,
# which the schedule's notice carries. This is a list of phrases, not a reading of the goal: one it does not know asks
# for nothing (the run is as it was), and one it reads wrongly (a notification sent to another) fails with a result that
# names the tool and what to change.
_NOT_REFUSED: str = r"(?<!not )(?<!n't )(?<!never )"
_NOT_REFUSED_FI: str = r"(?<!älä )(?<!ei )"
_OWNER: str = r"(?:me|us|the\s+(?:owner|user))"
# Finnish: who is told ("minulle", "meille", the owner, the user), and the notification's own forms (ilmoitus,
# ilmoitusta, ilmoituksen, ilmoituksia).
_TOLD_FI: str = r"(?:minulle|meille|omistajalle|käyttäjälle)"
_FI_NOTIFICATION: str = r"ilmoitu(?:s|sta|ksen|ksia)"
# What follows "a notification" when it names another thing ("notification email"), not the notification itself.
_NOT_A_THING: str = (
    r"(?!\s+(?:e-?mails?|badges?|settings?|screens?|banners?|cent(?:er|re)s?|templates?|texts?|preferences?"
    r"|permissions?)\b)"
)
_NOTIFICATION_REQUESTS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        _NOT_REFUSED + r"\bnotify\s+" + _OWNER + r"\b",
        _NOT_REFUSED + r"\b(?:use|call)\s+(?:the\s+)?notify\b",
        _NOT_REFUSED
        + r"\b(?:send|give|push)\s+(?:(?:me|us|him|her|them|the\s+(?:owner|user))\s+)?"
        + r"(?:an?\s+(?:\w+\s+)?notifications?|notifications)\b"
        + _NOT_A_THING,
        _NOT_REFUSED
        + r"\b(?:show|display)\s+(?:"
        + _OWNER
        + r"\s+an?\s+(?:\w+\s+)?notifications?\b"
        + r"|an?\s+(?:\w+\s+)?notifications?\s+(?:to\s+"
        + _OWNER
        + r"\b|at\s+\d|with\s+(?:the\s+)?title\b))",
        r"\bbildirim\w*\s+(?:gönder(?:in|iniz|mek)?|at|atın|yap(?:ın|mak)?|ver(?:in|mek)?|göster(?:in|mek)?"
        r"|yolla(?:yın|mak)?)\b",
        r"\bbana\s+bildir(?:in|iniz)?\b",
        # "ilmoitus" is also an ad ("hakemus tähän ilmoitukseen": an application to this ad): only the
        # notification's own forms (not the ad's "ilmoitukseen", "ilmoituksesta"), and only right after the verb or
        # after the one who is told, name a notification.
        _NOT_REFUSED_FI + r"\blähetä\s+(?:" + _TOLD_FI + r"\s+)?" + _FI_NOTIFICATION + r"\b",
        _NOT_REFUSED_FI + r"\b(?:näytä|anna)\s+" + _TOLD_FI + r"\s+" + _FI_NOTIFICATION + r"\b",
        _NOT_REFUSED_FI + r"\bilmoita\s+(?:minulle|meille)\b",
    )
)


def goal_asks_notification(goal: str) -> bool:
    """Whether ``goal`` asks for a notification to the owner (:data:`_NOTIFICATION_REQUESTS`)."""
    return any(request.search(goal) is not None for request in _NOTIFICATION_REQUESTS)


def tools_needed(mode_tools: Iterable[str], goal: str, source: str) -> tuple[str, ...]:
    """The tools of Dot's a run cannot do its job without (item 1400): ``finish``, which the model ends the run with,
    where its mode has it (``mode_tools``: a chat has none and ends with its last reply), and ``notify`` when the run
    is a schedule's firing (``source``) whose ``goal`` asks for a notification: nobody is there to read an answer, so
    a notification is how the owner is told, and a run that could not send one has not done its job. A run the owner
    watches is not held to it. No other rule: a run that calls no tool is a run that answered."""
    offered: frozenset[str] = frozenset(mode_tools)
    needed: list[str] = [FINISH_TOOL] if FINISH_TOOL in offered else []
    if source == SCHEDULE_SOURCE and goal_asks_notification(goal):
        needed.append(NOTIFY_TOOL)
    return tuple(needed)


def missing_tools(needed: Iterable[str], present: Iterable[str]) -> tuple[str, ...]:
    """The ``needed`` tools that are not among those ``present``, in the order of ``needed``."""
    held: frozenset[str] = frozenset(present)
    return tuple(name for name in needed if name not in held)


def _tools_named(names: Sequence[str]) -> str:
    return f"Dot's {' and '.join(names)} tool{'s' if len(names) > 1 else ''}"


def tools_not_given(missing: Sequence[str], mode: RunMode, agent: str | None, context: JsonObject) -> ClaudeCodeError:
    """What ends a run at its start when Dot's own list for it (its mode, its agent's tools, Settings) leaves out a tool
    it cannot work without (item 1400). The owner reads it as the run's result, on the schedule's History and in the
    notice of its end: what is missing, why, and what to change. A change is needed, so no try again follows
    (:func:`dotagent.core.errors.failure_kind`: a plain :class:`ClaudeCodeError` lasts). ``agent`` is the name of the
    agent whose tools are a list of their own and name none of ``missing``, else ``None``."""
    these: str = "them" if len(missing) > 1 else "it"
    cause: str = (
        f"The tools of the agent {agent} are a list of their own that leaves {these} out: add {these} to the agent's "
        "tools, then run the task again."
        if agent is not None
        else f"The tools Dot gives a {mode} run (its mode and Settings decide them) do not include {these}."
    )
    return ClaudeCodeError(
        f"Dot ended this task before it began: it needs {_tools_named(missing)}, and this run was not given {these}, "
        f"so it could not do its job. {cause} Nothing was done.",
        {**context, "needed_missing": list(missing), "why": "not_given"},
    )


def tools_not_listed(missing: Sequence[str], listed: Iterable[str], context: JsonObject) -> ClaudeCodeBroke:
    """What ends a run at its start when Claude Code's first line lists none of a tool Dot's bridge offered it and the
    run cannot work without (item 1400). The program's own session came up short, which may not happen again, so a
    schedule tries its task once more (:func:`dotagent.core.errors.failure_kind`: a :class:`ClaudeCodeBroke` passes)."""
    these: str = "them" if len(missing) > 1 else "it"
    names: str = ", ".join(sorted(listed)) or "none"
    return ClaudeCodeBroke(
        f"Dot ended this task before it began: it needs {_tools_named(missing)}, and Claude Code did not list {these} "
        f"among the tools Dot's bridge gave it (it listed: {names}), so the model could not have used {these}. "
        "Nothing was done.",
        {**context, "needed_missing": list(missing), "why": "not_listed"},
    )


# The name of the door of every run in Claude Code (item 1052): each run is a process of its own that is given its door
# alone (``--strict-mcp-config``), and its secret is what lets its requests in, so the name need not tell chats apart.
# One name keeps the tools' names, and so the head of every chat's prompt, the same, and Anthropic's cache of that head
# is read by each new chat instead of written again (with 480 tools before item 1053: 151,000 tokens read instead of
# 158,000 written, the first word in 3.9 s instead of 11.7; measured 2026-11-08).
CLAUDE_DOOR: str = "dot"


# What turns on Claude Code's own search of the door's tools (item 1053, :data:`SEARCH_TOOL`), the one tool of its own a
# run's model has, whatever the size of the door (Claude Code's own threshold would leave it off for a small one): the
# door's tools are not put in the prompt, only their names; the model looks a tool up when it needs it and calls it as
# before, through the door and the run's gate. It reaches nothing but the door's list. With 296 tools, as many as the
# owner's servers give, a new chat wrote 10,800 tokens to the cache instead of 99,000 and its first word came in 1.2 s
# (measured 2026-11-08; on the owner's Dot a two-line answer had read 169,000 tokens and come 4 to 26 s after the
# message).
SEARCH_ENV: dict[str, str] = {"ENABLE_TOOL_SEARCH": "true"}

# The door's tools whose definitions are in the prompt from the start, not looked up (item 1341): the ones the shell's
# own description sends the model to, which it called by their names alone, without a look-up. On the owner's Mac, on
# claude_code:sonnet, three of seven calls of terminal_open came with no argument, and wait_until's with arguments
# guessed (item 1340); each was refused and sent again. A probe with Claude Code 2.1.330 showed it: a tool not looked
# up was called with a name for its argument the model made up. ``schedule_delete``, which the prompt's schedules
# section sends the model to (item 2693): on claude_code:sonnet 7 of its 30 calls, from 2026-11-30 to 2026-12-05, came
# with ``id`` for its ``schedule_id`` (the name recall's argument has), not looked up, each refused and sent again.
LOADED_TOOLS: frozenset[str] = frozenset({"terminal_open", "wait_until", "schedule_delete"})

# The core tools a run looks up all the same (item 3957): in two weeks of the owner's runs (1,905) each was called in
# two at most, and their definitions, a fifth of the core group's, were sent again with every step of every run. Not
# ``ask_secret`` (item 4376): looked up, no run called it in the 14 days to 2026-12-28, though the prompt names it,
# while 18 answers asked for a password or a key in words.
LOOKED_UP_CORE: frozenset[str] = frozenset({"assign_work", "close_question", "find_help", "review_work", "work_orders"})

# What a code review's run (the pre-push review) starts with (item 3957): 99.5 % of the calls of 1,475 reviews in two
# weeks were of these; it can look up every other tool it is given.
REVIEW_LOADED: frozenset[str] = frozenset({"read_file", "search_files", "find_files", "list_dir", "finish"})


def loaded_tools(names: Iterable[str], source: str) -> frozenset[str]:
    """The tools of ``names`` whose definitions are in the prompt of a run of ``source`` from the start: a code review's
    :data:`REVIEW_LOADED`; any other's :data:`LOADED_TOOLS` and every tool of Dot's core group (item 1692) but
    :data:`LOOKED_UP_CORE`, as Dot's own loop gives a run whose tools come in groups the core ones whole and the
    others by use_tools. The audit of 2026-11-24 measured "Invalid arguments" in 24 of 124 runs on the plan (19 %)
    against 10 of 162 in Dot's own loop (6 %), most of them core tools called before they were looked up (delegate's
    step as a string, notify without its title)."""
    if source == REVIEW_SOURCE:
        return REVIEW_LOADED & frozenset(names)
    return frozenset(
        name for name in names if name in LOADED_TOOLS or (group_of(name) == CORE_GROUP and name not in LOOKED_UP_CORE)
    )


def dot_tool(tool: str, door: str) -> str | None:
    """The name of Dot's tool a block of a step calls through ``door``, ``None`` for a look-up of one (item 1053), which
    is Claude Code's own and not a call of Dot's."""
    prefix: str = tool_prefix(door)
    return tool.removeprefix(prefix) if tool.startswith(prefix) else None


def _offered_specs(run: RunRecord, tools: ToolRegistry) -> tuple[ToolSpec, ...]:
    """The specs of ``tools`` as ``run`` is offered them, with the background options its chat can use."""
    specs: tuple[ToolSpec, ...] = tuple(tool.spec for tool in tools.tools.values())
    return terminal_specs_for_run(specs, run)


def door_specs(specs: Iterable[ToolSpec]) -> tuple[ToolSpec, ...]:
    """``specs`` in the order of their names (item 1052): the tools head the prompt, and the same tools in the same
    order are the same head, which Anthropic's cache reads, whatever order the servers connected in."""
    return tuple(sorted(specs, key=lambda spec: spec.name))


def mcp_config(door: Door, url: str) -> JsonObject:
    """The MCP configuration the program is given: the door alone, over HTTP, its secret in its header."""
    return {"mcpServers": {door.name: {"type": "http", "url": url, "headers": {"Authorization": authorization(door)}}}}


def write_mcp_config(folder: Path, config: JsonObject) -> Path:
    """Write ``config`` to a new file only the owner reads (0600) in ``folder``. Blocking."""
    return _write_private(folder / "mcp.json", dumps_compact(config))


def write_prompt(folder: Path, prompt: str) -> Path:
    """Write the run's system prompt to a new file only the owner reads (0600) in ``folder``: since item 1691 it is
    Dot's whole prompt (what Dot knows of the owner, the team, the skills), which the program's arguments, shown by
    ``ps`` to every process of the owner, must not carry (the pre-push review). Blocking."""
    return _write_private(folder / "prompt.md", prompt)


def _write_private(path: Path, text: str) -> Path:
    descriptor: int = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, _SECRET_FILE)
    with os.fdopen(descriptor, "w", encoding="utf-8") as written:
        written.write(text)
    return path


def _finish_nudges(source: str, last_text: str, configured: int) -> int:
    """How often a turn that ended in words is sent back for its ``finish``. A review's words are its verdict: sent
    back, all 498 of two weeks said them a second time (item 4392)."""
    return 0 if source == REVIEW_SOURCE and last_text else configured


def claude_argv(
    program: str,
    model: str,
    effort: Effort | None,
    speed: Speed,
    prompt_file: Path,
    config_file: Path,
    door: str,
    resume: str | None,
) -> tuple[str, ...]:
    """The command of a run: ``model`` (Claude Code's alias) at ``effort`` (``--effort``, a level of
    :func:`run_effort`; none for a model without levels) and ``speed`` (fast mode through ``--settings``, the
    one settings source a run reads, item 1014; :func:`run_speed`), with what ``prompt_file`` holds after Claude
    Code's own system prompt (at every start: the program records it with the session, which a resume sends as
    recorded until a compaction renders it again), the door ``door`` of ``config_file`` as its only MCP server and its
    tools as the only ones, in the session ``resume`` names or a new one; its input and output are lines of JSON. No
    summary of the model's thinking is asked for (item 4400): the program holds a step back until it is written."""
    again: tuple[str, ...] = () if resume is None else ("--resume", resume)
    fast: tuple[str, ...] = ("--settings", FAST_SETTINGS) if speed == "fast" else ()
    level: tuple[str, ...] = () if effort is None else ("--effort", effort)
    return (
        program,
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--include-partial-messages",
        "--replay-user-messages",
        "--verbose",
        "--model",
        model,
        *level,
        *fast,
        "--append-system-prompt-file",
        str(prompt_file),
        "--tools",
        SEARCH_TOOL,
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        str(config_file),
        "--disable-slash-commands",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        *again,
        "--allowedTools",
        f"mcp__{door},{SEARCH_TOOL}",
    )


def system_prompt(dot_prompt: str, door: str, tools: Sequence[str], workspace: Path) -> str:
    """What the model is told besides Claude Code's own prompt (item 1691): ``dot_prompt``, the system prompt Dot's own
    loop gives a run with the door's ``tools`` (its character, how to work, the owner, the skills, the team, what Dot
    learned), then what this harness changes of it (:data:`_HARNESS`)."""
    ending: str = _ENDS_WITH_FINISH if FINISH_TOOL in tools else _ENDS_WITH_REPLY
    harness: str = _HARNESS.format(door=door, workspace=workspace, ending=ending)
    return f"{dot_prompt}\n\n{harness}"


# Whose words a message sent to the program is: the owner's own, a helper's report, or anything else of Dot's.
type _Whose = Literal["owner", "report", "dot"]


class OwnerUnread:
    """The owner's own messages sent to the program that it has not taken in yet (item 1685), and the reports of helpers
    beside them (item 4406): the program takes a message in at the end of the tool call at work, which it says
    (``Taken``), so a wait of Dot's (``wait_until``) that gives way to one has the model read it at once (measured on
    Claude Code 2.1.331). The run counts them; a wait gives way to a message once."""

    def __init__(self) -> None:
        self._counts: dict[_Whose, Unread] = {"owner": Unread(), "report": Unread(), "dot": Unread()}
        self._written: int = 0
        self._changed: asyncio.Event = asyncio.Event()

    def sent(self, whose: _Whose, written: bool) -> None:
        """One of ``whose`` messages went to the program; ``written`` says that the owner wrote it of their own accord,
        and did not answer a card with it."""
        self._counts[whose].put += 1
        self._written += written
        self._changed.set()

    def taken(self, whose: _Whose) -> None:
        """The program took in one of ``whose`` messages."""
        self._counts[whose].taken += 1

    def owner_unread(self) -> bool:
        return self._counts["owner"].left()

    def owner_messages(self) -> int:
        return self._written

    def heed_owner(self) -> None:
        self._counts["owner"].heed()

    async def owner_arrival(self) -> None:
        while not self.owner_unread():
            self._changed.clear()
            await self._changed.wait()

    def report_unread(self) -> bool:
        return self._counts["report"].left()

    def heed_reports(self) -> None:
        self._counts["report"].heed()

    async def news_arrival(self) -> None:
        while not (self.owner_unread() or self.report_unread()):
            self._changed.clear()
            await self._changed.wait()


@dataclass(frozen=True)
class _Pending:
    """A message sent to the program that it has not taken in: ``keep`` says it is sent again to the program that goes
    on when this one is cut before it takes it in (item 1581), ``whose`` it is (items 1685 and 4406), ``chat``
    how many of the chat's messages the session has heard once it takes this one in (item 2434): the chat's length
    after the message it carries, 0 for a note of Dot's, which is none of the chat's."""

    text: str
    images: tuple[ImageData, ...]
    keep: bool
    whose: _Whose
    chat: int


@dataclass
class _Quiet:
    """When the program last wrote a line or a call of Dot's tool for it ended, and how many of those are at work: the
    watchdog does not count a call's wait (an approval the owner takes a while over) as silence. ``queue`` is what the
    run reads, which a call's emergency stop reaches (item 1076)."""

    heard: float
    queue: "asyncio.Queue[_Item]"
    working: int = 0
    # When the program last wrote a line (``heard`` also moves when a call of Dot's tool ends): a cut says how long it
    # had been silent (item 1580).
    wrote: float = field(default_factory=time.monotonic)
    # When the model was last asked for a reply (item 2303): a message sent, a call of Dot's tool ended or a step ended,
    # from which a step's ``model_call`` counts its seconds and its first word.
    asked: float = field(default_factory=time.monotonic)
    # The tools whose call, since the last step began, was an action the policy keeps for the owner even in yolo (a
    # message or mail sent for them, a payment, a public post): a program cut now may have done it without the model
    # reading its result, and the run is not continued (item 1581). A step that begins says the model read the results.
    outward: list[str] = field(default_factory=list)
    # What the model's finish said (item 1076): how the run ends, its answer and what it needs from the owner.
    finished: FinishArgs | None = None
    # The messages sent on while the run is open, and how many had been sent when the step at work began: a finish
    # called in a step a message arrived during was called before that step read it (item 4104).
    steered: int = 0
    step_steered: int = 0
    # The finish that a message of the owner's dropped, until one stands again (item 4104).
    dropped: DroppedFinish | None = None
    # Since when the owner holds the run with a ✋ (item 1076), None while they do not. ``resting_since`` is when its
    # turn ended while held: the program waits for the owner then, its silence is no fault, and the hold's time counts
    # from it, so a turn at work (a tool, an approval) is never cut by it, unlike Dot's own loop, which counts from the
    # ✋ but cannot be held mid-step.
    held_since: float | None = None
    resting_since: float | None = None
    # The owner's own messages and helpers' reports the program has not taken in, which end a wait of Dot's (items 1685
    # and 4406).
    owner: OwnerUnread = field(default_factory=OwnerUnread)
    # Whether the reply at work called a tool, and whether it is being ended for a message of the owner's (item 4313): a
    # call that comes then is not begun, as the program would throw its result away half done.
    acted: bool = False
    cutting: bool = False
    # Held while a delegate call closes its step of the plan, which is read and written whole: delegates may end
    # together (item 4392).
    closing_steps: asyncio.Lock = field(default_factory=asyncio.Lock)
    # The calls at work that hand work over and wait for the helper (item 4406, :func:`_cut_waits`).
    waits: set[asyncio.Task[ToolOutcome]] = field(default_factory=set)

    def end_text(self, answer: str) -> str:
        """What the run ends with and the chat keeps as its closing message: the answer of the finish that stands, else
        a dropped one's with the replies since, else ``answer``, the model's last."""
        if self.finished is not None:
            return self.finished.answer
        return answer if self.dropped is None else dropped_outcome(self.dropped, None).result


type _OutcomeRunner = Callable[[ToolCall], Awaitable[ToolOutcome]]


@dataclass
class _Record:
    """What Dot's own loop keeps of a run that a run on the plan keeps too (item 1694): the conversation as its goal
    check and its lessons read it (the goal, the model's words, each call of Dot's tool with its result, the owner's
    messages and Dot's notes), the facts the calls showed (:class:`RunFacts`), and how the end of its work went: the
    replies it was told to finish after (``nudges``), the plan reminders, the times the goal check sent it back and the
    end the check settled, ``None`` while none did."""

    goal: Message
    history: list[Message]
    facts: RunFacts
    # What the run did, as the loop's ledger keeps it: what a failure the owner reads says it did last and touched.
    ledger: RunLedger
    used_tools: bool = False
    nudges: int = 0
    plan_reminders: int = 0
    plan_handed: bool = False
    sent_back: int = 0
    # Whether the run was sent back once for acts no call of it was seen to hold (item 2096), or for an outcome the
    # owner's request owes that its record does not show delivered (item 2581): one reminder for both.
    evidence_reminded: bool = False
    settled: RunOutcome | None = None
    # The newest words a step showed, by its step (item 3503), and the replies told to finish since the run last acted
    # (``NO_TOOL_NOTE``): a finish may restate them, as in Dot's own loop (item 620).
    said: tuple[int, str] | None = None
    noted: list[tuple[int, str]] = field(default_factory=list)
    # The words of the last step that called finish, by its step: the answer may say them again (item 3950).
    beside: tuple[int, str] | None = None
    # The replies the last finish restates, which the run's end names (``restated``), so the pages drop them.
    restating: Restating = NOTHING_RESTATED

    def called(self, outcome: ToolOutcome, result: ToolResult) -> None:
        """A call of Dot's tool ended with ``result`` (its ``outcome``'s, with what Dot added to it)."""
        self.used_tools = True
        # A step that acts starts the count of replies told to finish again, as in Dot's own loop.
        self.nudges = 0
        # A call that is not the finish goes on with the work: the replies told to finish were steps announced.
        if outcome.call.name != FINISH_TOOL:
            self.noted = []
        self.history.extend((assistant_message("", None, (outcome.call,)), tool_message(outcome.call, result.text, ())))
        self.facts = with_outcomes(self.facts, (outcome,))
        self.ledger = with_actions(self.ledger, [(outcome.call, not result.is_error, result.text)])


# The calls that wait for a helper as long as it works; ``update_plan`` waits for those it hands the plan's steps to.
_HANDS_OVER: frozenset[str] = frozenset({DELEGATE_TOOL, MESSAGE_AGENT_TOOL, UPDATE_PLAN_TOOL})


async def _outcome_of(quiet: _Quiet, run: _OutcomeRunner, call: ToolCall) -> ToolOutcome:
    """What ``call`` came to, run in a task of its own, which is among :attr:`_Quiet.waits` while it waits for a
    helper: one ended there answers a program that is gone."""
    work: asyncio.Task[ToolOutcome] = asyncio.ensure_future(run(call))
    if call.name in _HANDS_OVER:
        quiet.waits.add(work)
        work.add_done_callback(quiet.waits.discard)
    try:
        return await work
    except asyncio.CancelledError:
        request: asyncio.Task[object] | None = asyncio.current_task()
        if request is not None and request.cancelling():
            raise
        raise ClaudeCodeError("the program that made this call is gone", {"tool": call.name}) from None


async def _cut_waits(quiet: _Quiet) -> None:
    """End the calls that wait for a helper once the program that made them is gone (item 4406). One that is killed
    says nothing, so its call waited on, and the helper's report was the answer to a request nobody read. What becomes
    of the helper is the manager's (``RunManager._after_cut``): it works on for a run that goes on, and ends with one
    that ends."""
    cut: tuple[asyncio.Task[ToolOutcome], ...] = tuple(quiet.waits)
    for work in cut:
        work.cancel()
    await asyncio.gather(*cut, return_exceptions=True)


async def _watched_call(
    quiet: _Quiet, record: "_Record", chat: ChatCalls, agent: AgentRun, run: _OutcomeRunner, call: ToolCall
) -> ToolResult:
    """Run a call of Dot's tool for the program. It runs in the bridge's task, not the run's (item 1076): the owner's
    emergency stop that it meets (the pointer in a corner of the screen) ends the run as one, as in Dot's own loop, not
    as an error the model reads and goes past. (A Stop cuts it already: the program ended, its request is cancelled.)"""
    if quiet.cutting:
        return ToolResult(text=_NOT_BEGUN, images=(), is_error=True, refused=True)
    quiet.acted = True
    quiet.working += 1
    # A finish ends Dot's own runs on the spot; here the program's turn can go on after it, and what it does then (a
    # check that fails, a fix) is newer than what the finish said: a later call drops it, as a message does.
    if call.name != FINISH_TOOL:
        quiet.finished = None
        quiet.dropped = after_work(quiet.dropped)
    try:
        await chat.begins(call)
        outcome: ToolOutcome = await _outcome_of(quiet, run, call)
        async with quiet.closing_steps:
            result: ToolResult = await _after_call(agent, outcome)
        await chat.ended(call, result.text, result.images)
        record.called(outcome, result)
        # The model's finish, as Dot's own loop reads its own (item 1076): the run ends as it says, not "done" whatever
        # it said; a finish the gate refused or that did not parse says nothing.
        if call.name == FINISH_TOOL and not result.is_error:
            finish: FinishArgs = FinishArgs.model_validate(call.arguments)
            if quiet.steered == quiet.step_steered:
                quiet.finished, quiet.dropped = finish, None
                result = result.model_copy(update={"text": f"{result.text} {_ENDED_BY_DOT}"})
            else:
                # Called in a step that a message arrived during: the model had not read it, so the finish is old.
                quiet.dropped = dropped_by_message(finish, quiet.dropped)
        return result
    except FailSafeTriggered as error:
        quiet.queue.put_nowait(_Broke(error))
        raise
    finally:
        quiet.working -= 1
        quiet.heard = quiet.asked = time.monotonic()


async def _door_of(
    agent: AgentRun, ref: ModelRef, tools: ToolRegistry, quiet: _Quiet, record: "_Record", vision: bool
) -> tuple[Door, ChatCalls]:
    """The run's door to ``tools``, each call of it run as :func:`_watched_call` runs one, and the calls as the chat
    keeps them (item 4061)."""
    context: ToolContext = await tool_context(agent, ref, frozenset(tools.tools), quiet.owner)
    calls: ChatCalls = ChatCalls(agent.runtime.store, agent.run.thread_id, context.output_chars, vision)
    run: _OutcomeRunner = partial(bridged_outcome, _noting_outward(quiet, tools), context, agent.gate)
    door: Door = new_door(
        CLAUDE_DOOR,
        door_specs(_offered_specs(agent.run, tools)),
        loaded_tools(tools.tools, agent.run.source),
        partial(_watched_call, quiet, record, calls, agent, run),
    )
    return door, calls


async def _after_call(agent: AgentRun, outcome: ToolOutcome) -> ToolResult:
    """What the model reads of a call of Dot's tool, once Dot's own loop has done what it does after one (item 1693): a
    delegate call that named a step of the plan closes it (:func:`close_delegated_steps`), and when it could not, the
    result says so, as the loop's note does."""
    note: str | None = await close_delegated_steps(agent, (outcome,))
    if note is None:
        return outcome.result
    return outcome.result.model_copy(update={"text": f"{outcome.result.text}\n\n{note}"})


def _noting_outward(quiet: _Quiet, tools: ToolRegistry) -> ToolRegistry:
    """``tools`` as they are, but a call whose action is one the policy keeps for the owner even in yolo (a message or
    mail sent for them, a payment, a public post) is noted in ``quiet`` as the tool classifies it, which is how the gate
    sees it too (item 1581): a call made inside another's (``code_run``'s) is noted all the same, as it goes through the
    same registry. Nothing waits, asks or refuses here."""

    def noting(tool: RegisteredTool) -> RegisteredTool:
        async def prepare(arguments: JsonObject, ctx: ToolContext) -> PreparedCall:
            prepared: PreparedCall = await tool.prepare(arguments, ctx)
            if outward(prepared.action):
                quiet.outward.append(tool.spec.name)
            return prepared

        return replace(tool, prepare=prepare)

    return ToolRegistry(tools={name: noting(tool) for name, tool in tools.tools.items()})


@dataclass
class _Step:
    """A reply of the model: its blocks' text and thinking, the tools it called, its tokens and why it stopped."""

    started: float
    # When the model was asked for it (``_Quiet.asked``).
    asked: float
    input_tokens: int
    cached_tokens: int
    output_tokens: int = 0
    stop_reason: str = ""
    kinds: dict[int, BlockKind] = field(default_factory=dict)
    texts: dict[int, str] = field(default_factory=dict)
    tools: list[str] = field(default_factory=list)

    def text(self, kind: BlockKind) -> str:
        return "".join(text for index, text in sorted(self.texts.items()) if self.kinds.get(index) == kind)


def plan_step_call(run_id: str, model: str, step: _Step, ended: float) -> ModelCall:
    """A step of a run on the Claude plan as a ``model_call`` (item 2303): from when the model was asked to the step's
    end, its first word when its reply began (the program's ``message_start``), and its tokens. Pure."""
    return ModelCall(
        run_id=run_id,
        purpose="step",
        model=model,
        session_key=f"{run_id}:plan",
        seconds=max(0.0, ended - step.asked),
        first_token_seconds=max(0.0, step.started - step.asked),
        input_tokens=step.input_tokens,
        output_tokens=step.output_tokens,
        cached_tokens=step.cached_tokens,
        error=None,
    )


@dataclass(frozen=True)
class _Ended:
    """The program's output ended."""


@dataclass(frozen=True)
class _Stopped:
    """The run was stopped."""


@dataclass(frozen=True)
class _Silent:
    seconds: float


@dataclass(frozen=True)
class _Broke:
    error: BaseException


type _Item = str | UserInput | _Ended | _Stopped | _Silent | _Broke


class _SessionFull(Exception):
    """The run's session has grown to ``[providers.claude_code] run_ceiling_tokens`` (item 2634): a step that reads
    ``tokens`` began after the run's ``step`` steps, with no call of Dot's tools at work, and the run moves to a new
    session before it (:meth:`_Cuts.move`)."""

    def __init__(self, tokens: int, step: int) -> None:
        super().__init__(f"the run's Claude Code session reached {tokens} tokens")
        self.tokens: int = tokens
        self.step: int = step


@dataclass
class _Follow:
    """One run's following of the program: what it has seen so far, and what it sends."""

    agent: AgentRun
    stdin: asyncio.StreamWriter
    # The chat's door (``dot_1a2b3c4d``): its tools are named ``mcp__dot_1a2b3c4d__<tool>`` in the program.
    door: str
    vision: bool
    queue: asyncio.Queue[_Item]
    started: float
    limits: RunLimits | None
    quiet: _Quiet
    # The run's calls as the chat keeps them (item 4061).
    calls: ChatCalls
    # ``[providers.claude_code] run_ceiling_tokens`` (item 2634), and whether the session at work had a step below it:
    # one whose seed alone is past it does not move again.
    ceiling: int
    grown: bool = False
    # Told when a step begins near the ceiling (item 4290): :meth:`_Cuts.write_ahead`.
    nearing: Callable[[], None] | None = None
    told: LimitReached | None = None
    since_told: int = 0
    over: LimitReached | None = None
    steps: int = 0
    sent: int = 0
    # The messages the program said it took in, and whether one came after the turn's last step began (taken then, it
    # waits for a turn of its own; one taken before a step is that step's to answer).
    taken: int = 0
    taken_since_step: bool = False
    # One entry for each message sent to the program that it has not taken in yet, in the order sent (a note of Dot's
    # about the cut too, which is not sent again but which the program takes in all the same), so that each ``Taken``
    # takes out its own message. And how many steps the run had when this program began.
    pending: list[_Pending] = field(default_factory=list)
    steps_before: int = 0
    # Why fast mode was off though the run asked for it, said with its answer (item 1014); "" when it was not.
    fast_off: str = ""
    answer: str = ""
    session_id: str = ""
    # How many of the chat's messages the session took in (item 2434): a prefix of the chat, as each message is taken
    # in the order sent (:attr:`_Pending.chat`); 0 again when a new session starts. What a run that ends keeps as the
    # session's ``seen``.
    heard: int = 0
    # Whether the session at work was begun after the run's first one, in place of a full or cut one (item 4187).
    begun_midrun: bool = False
    # The input tokens of the run's last step: how large the session is, which the chat keeps for its next run (item
    # 2474).
    last_input: int = 0
    # The chat's length once the run's goal and its notes were added to it: each message the owner sends while the run
    # works comes after them (``added``).
    opened: int = 0
    inited: bool = False
    step: _Step | None = None
    finish: str = ""
    window: LimitWindow | None = None
    added: int = 0
    # The message :meth:`steer` took and the chat does not hold yet: the run's end gives it back (item 3849).
    unstored: UserInput | None = None
    # What waits unsent and unheard while the owner holds the run, in the order it goes (item 4188): a note of
    # Dot's that came under the hold, and what a program that goes on would be sent first.
    waiting: list[_Pending] = field(default_factory=list)
    # The tools of Dot's the run cannot work without (:func:`tools_needed`), which the init line must list.
    needed: tuple[str, ...] = ()
    # What the goal check and the lessons read (item 1694), the goal mode's checker (``None`` outside goal mode), and
    # the text of the model's last step.
    record: _Record | None = None
    checker: GoalChecker | None = None
    last_text: str = ""
    # Whether a message of the chat that a refused program took in is in no session (:meth:`_Cuts._anew`).
    dropped: bool = False
    # Whether the program can end a reply it writes, and how often it was asked to with no cut turn seen since (item
    # 4313).
    interrupts: bool = False
    cuts: int = 0
    # Whether the last reply called finish and nothing else, whether the program has that call's result, and whether it
    # was then asked to end the turn (:meth:`_end_turn`, item 4393).
    only_finish: bool = False
    finish_read: bool = False
    turn_ended: bool = False
    stream: StreamMask = field(init=False)

    def __post_init__(self) -> None:
        self.stream = StreamMask(self.show, STREAM_WINDOW_S)

    @property
    def runtime(self) -> Runtime:
        return self.agent.runtime

    @property
    def length(self) -> int:
        """The chat's length: the run's goal and notes, what the owner sent since and the calls kept (item 4061)."""
        return self.opened + self.added + self.calls.rows

    @property
    def heard_now(self) -> int:
        """How many of the chat's messages the session has: with every message sent taken in, all of them, as the calls
        since are its own; else those up to the last it took, also while a program that goes on has not been sent what
        the cut one never took in (it has not said what its model has)."""
        whole: bool = self.heard > 0 and self.inited and not self.pending and not self.waiting and not self.dropped
        if whole:
            return self.length
        # Short of anything waiting, though the owner's own word since it was taken in (item 4188).
        return min([self.heard, *(one.chat - 1 for one in self.waiting if one.chat)])

    async def show(self, delta: StreamDelta) -> None:
        mark_run(self.agent.run.id, PROVIDER_FIRST_TOKEN)
        await self.emit("delta", delta_event(delta, self.steps + 1, said_in_harness(self.agent.run.mode)), False)

    async def emit(self, kind: str, data: JsonObject, persisted: bool) -> None:
        await self.runtime.bus.emit(self.agent.run.id, kind, data, persisted)

    async def preparing(self, active: bool) -> None:
        """Say that the step writes a tool call, or no longer does (item 4008), as the router says it of Dot's own."""
        await self.emit(TOOL_PREPARATION_EVENT, {"step": self.steps + 1, "preparing": active}, False)

    async def send(self, message: _Pending) -> None:
        """A message to the model, on the program's input (:class:`_Pending` says what it is)."""
        self.sent += 1
        self.pending.append(message)
        self.quiet.asked = time.monotonic()
        await self._write(user_line(message.text, message.images))

    async def _write(self, line: str) -> None:
        try:
            self.stdin.write(line.encode("utf-8"))
            await self.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as error:
            raise ClaudeCodeCut(
                "Claude Code stopped reading its input before the run ended",
                {"run_id": self.agent.run.id, "error": str(error)},
            ) from error

    async def _cut_reply(self) -> None:
        """End the reply the model writes, so that it reads the owner's own message now and not once it is done (item
        4313), as Dot's own loop does (item 509). Not once the reply called a tool: the call may be half done, and the
        program hands the message over as it ends."""
        quiet: _Quiet = self.quiet
        writing: bool = self.step is not None and self.step.stop_reason == ""
        if not (self.interrupts and writing) or quiet.acted or quiet.working or quiet.cutting or self.turn_ended:
            return
        quiet.cutting = True
        self.cuts += 1
        log.info("step_steered", run_id=self.agent.run.id, step=self.steps + 1, model=self.agent.run.model)
        await self._write(interrupt_line())

    async def _end_turn(self) -> None:
        """End the program's turn once its model's finish stands (item 4393), as Dot's own loop ends there: the program
        asks its model once more, 2.6 s at the median, for words the chat never shows. Only after a reply that called
        finish alone, closed and with its result read, and with no message on its way."""
        if not (self.interrupts and self.only_finish and self.finish_read and self.quiet.finished is not None):
            return
        if self.step is not None or self.quiet.working or self.quiet.held_since is not None:
            return
        if self.pending or self.taken_since_step:
            return
        self.only_finish, self.turn_ended = False, True
        await self._write(interrupt_line())

    async def _reply_closed(self, step: _Step) -> None:
        """A reply closed: a step of the run, unless it was ended half way (:meth:`_cut_reply`), whose words are taken
        off the page as Dot's own loop takes them (item 509)."""
        if (self.cuts or self.turn_ended) and step.stop_reason == "":
            await self.stream(StreamDelta(kind="reset", text=""))
            await self.preparing(False)
            # What it read was read on the owner's plan all the same.
            await self.runtime.store.add_run_tokens(self.agent.run.id, step.input_tokens, step.output_tokens)
            return
        self.quiet.cutting = False
        await self.step_ended(step)

    async def send_outgoing(self, messages: list[_Pending]) -> None:
        """Send what a program that goes on is sent first: while held it waits and the program rests (item 4188),
        sent only once the hold ends, unless a brief or seed tells it (:meth:`absorb_waiting`)."""
        if self.quiet.held_since is None:
            for index, message in enumerate(messages):
                try:
                    await self.send(message)
                except BaseException:
                    # What was never attempted waits again, in order: a continuation sends it, and with none
                    # the session stays short of it for the next run (item 4188).
                    self.waiting = [*messages[index + 1 :], *self.waiting]
                    raise
            return
        self.waiting.extend(messages)
        if self.quiet.resting_since is None:
            self.quiet.resting_since = time.monotonic()

    def take_waiting(self) -> list[_Pending]:
        waiting: list[_Pending] = self.waiting
        self.waiting = []
        return waiting

    def absorb_waiting(self) -> None:
        """What waits is told by a brief or seed: it goes no more beside it (item 4188)."""
        for one in self.waiting:
            self.quiet.owner.taken(one.whose)
        self.waiting = []

    async def follow(self) -> str:
        """Read the program's output until a result comes after the program took in each message sent; the model's
        last answer."""
        try:
            return await self._follow()
        finally:
            # A step that failed leaves no words heard for a timer to show after it (item 2198).
            self.stream.drop()

    async def _follow(self) -> str:
        while True:
            item: _Item = await self._next()
            match item:
                case _Stopped():
                    raise RunCancelled("the run was stopped", {"run_id": self.agent.run.id})
                case _Ended():
                    raise ClaudeCodeCut(
                        "Claude Code ended before it answered", {"run_id": self.agent.run.id, "inited": self.inited}
                    )
                case _Silent(seconds=seconds):
                    raise ClaudeCodeBroke(
                        f"Claude Code said nothing for {round(seconds)} s while none of Dot's tools worked for it, so "
                        "Dot ended it",
                        {"run_id": self.agent.run.id, "silence_s": round(seconds, 1)},
                    )
                case _Broke(error=error):
                    raise error
                case UserInput():
                    await self.steer(item)
                case str():
                    event: ClaudeEvent | None = read_line(item)
                    # A run the owner holds with a ✋ (item 586) does not end with the turn: it waits for what they
                    # write next, or their ✋ taken back, as Dot's own loop does (item 1076).
                    # A run past its limit ends all the same.
                    if event is not None and await self.seen(event):
                        if self.over is not None or (self.quiet.held_since is None and await self.settle()):
                            return self.answer
                        if self.quiet.held_since is None:
                            # Sent back to work (item 1694): the note starts a turn of its own.
                            continue
                        # Held, the turn ended: the hold's time counts from now.
                        self.quiet.resting_since = time.monotonic()

    async def note(self, text: str) -> None:
        """A note of Dot's to the model that sends it back to work, as Dot's own loop stores one in its history."""
        if self.record is not None:
            self.record.history.append(user_message(text, ()))
        # Sent again to a program that goes on after a cut (item 1581), as the limit's note is; never the owner's words.
        await self.send(_Pending(text=text, images=(), keep=True, whose="dot", chat=0))

    async def settle(self) -> bool:
        """Whether the run ends now that the program's turn ended, decided as Dot's own loop decides at a reply that
        ends its work (item 1694): a run whose mode ends with ``finish`` and that did not call it after working is told
        to (``[agent] finish_nudges`` times), a finish with steps of the plan still open is reminded of them (``[agent]
        stall_limit`` times), and in goal mode the end goes to the goal check, which settles it or sends the run back
        to work with its reason, ``[agent] goal_patience`` times; a run whose plan stays open with no check ends failed.
        A run past its limit, a chat (no finish) and a run whose record is not kept end as they are."""
        record: _Record | None = self.record
        if record is None or FINISH_TOOL not in self.needed:
            return True
        config: AgentConfig = self.runtime.config.agent
        finished: FinishArgs | None = self.quiet.finished
        if finished is None:
            record.restating = NOTHING_RESTATED
        else:
            # The replies the finish restates, as Dot's own loop reads them (item 620): the finish takes the replies
            # told to finish before it, and one sent back is a new start for them (item 3503).
            record.restating = restating_of_run(self.agent, record.noted, record.said, record.beside, finished.answer)
            record.noted = []
            record.beside = None
        uncalled: RunOutcome | SendBack | None = uncalled_finish(
            finished,
            record.used_tools,
            record.nudges,
            _finish_nudges(self.agent.run.source, self.last_text, config.finish_nudges),
            self.last_text,
        )
        if isinstance(uncalled, SendBack):
            record.nudges += 1
            if uncalled.note == NO_TOOL_NOTE and record.said is not None and record.said not in record.noted:
                record.noted.append(record.said)
            await self.note(uncalled.note)
            return False
        dropped: RunOutcome | None = self._end_of_dropped(record, uncalled)
        if isinstance(uncalled, RunOutcome):
            record.settled = dropped or uncalled
            return True
        ended: RunOutcome = dropped or _turn_outcome(finished, self.last_text, self.answer)
        handed_back: RunOutcome | None = _hand_back_outcome(ended, self.agent.run, self.agent.inbox.asks())
        if handed_back is not None:
            record.settled = handed_back
            return True
        unclosed, plan_settled = await _settle_plan(self, record, config.stall_limit)
        if plan_settled is not None:
            return plan_settled
        verified: bool | None = await _settle_evidence(self, record, ended)
        if verified is not None:
            return verified
        owed: bool | None = await _settle_owed(self, record, ended)
        if owed is not None:
            return owed
        return await _settle_goal(self, record, ended, unclosed)

    def _end_of_dropped(self, record: _Record, unanswered: RunOutcome | None) -> RunOutcome | None:
        """The end of a run whose finish a message dropped and whose model never finished again (item 4104), ``None``
        for any other. The chat shows the replies since, so the end that says them again names them in ``record``."""
        if self.quiet.finished is not None or self.quiet.dropped is None:
            return None
        ended: RunOutcome = dropped_outcome(self.quiet.dropped, unanswered)
        record.restating = restating_of_run(self.agent, record.noted, record.said, record.beside, ended.result)
        return ended

    async def seen(self, event: ClaudeEvent) -> bool:
        """Show ``event``; whether the run is over after it."""
        match event:
            case Init():
                problem: str | None = init_problem(event, self.door)
                if problem is not None:
                    raise ClaudeCodeError(
                        f"Claude Code gave the model more than Dot's tools, so Dot ended the run: {problem}",
                        {"run_id": self.agent.run.id, "tools": list(event.tools)},
                    )
                # Before the model's first word (item 1400): a bridge that came up short, the run is over before it can
                # answer that its tools are gone.
                listed: frozenset[str] = listed_tools(event, self.door)
                absent: tuple[str, ...] = missing_tools(self.needed, listed)
                if absent:
                    raise tools_not_listed(absent, listed, {"run_id": self.agent.run.id, "tools": list(event.tools)})
                self.inited = True
                self.interrupts = event.interrupts
                self.session_id = event.session_id or self.session_id
            case LimitSeen(window=window):
                self.window = window
                if window_refused(window):
                    resets: float | None = limit_resets(window, "")
                    raise ClaudePlanLimitError(
                        limit_message(window, resets),
                        resets,
                        {"run_id": self.agent.run.id, "window": window.model_dump(mode="json")},
                    )
            case Taken():
                self.taken += 1
                self.taken_since_step = True
                if self.pending:
                    taken: _Pending = self.pending.pop(0)
                    self.heard = max(self.heard, taken.chat)
                    self.quiet.owner.taken(taken.whose)
                return False
            case Result():
                return await self.result(event)
            case _:
                if not self.inited:
                    raise ClaudeCodeError(
                        "Claude Code began to answer before it said what the model has, so Dot ended the run",
                        {"run_id": self.agent.run.id},
                    )
                await self.reply(event)
        return self.over is not None

    def weigh_session(self, tokens: int) -> None:
        """Before the step that begins reading ``tokens`` writes a word: end the session when it is full, as every call
        before the step ran to its end and the model read its result, or begin the note of its move when it is near."""
        if move_due(tokens, self.ceiling, self.grown, self.quiet.working, self.ending):
            raise _SessionFull(tokens, self.steps)
        if self.nearing is not None and note_due(tokens, self.ceiling, self.grown, self.ending):
            self.nearing()

    async def _block_began(self, step: _Step, event: BlockBegan) -> None:
        step.kinds[event.index] = event.kind
        if event.kind != "tool":
            return
        # The words before a call are shown before what the call does (item 2198).
        await self.stream.show_heard()
        await self.preparing(True)
        called: str | None = dot_tool(event.tool, self.door)
        if called is not None:
            step.tools.append(called)

    async def reply(self, event: StepBegan | BlockBegan | Delta | StepFinished | StepClosed | CallAnswered) -> None:
        match event:
            case CallAnswered():
                self.finish_read = True
                await self._end_turn()
            case StepBegan():
                self.weigh_session(event.input_tokens)
                self.taken_since_step = self.only_finish = self.finish_read = False
                self.quiet.step_steered = self.quiet.steered
                # The model read the results of the calls before this step: none of them is in flight now (item 1581).
                self.quiet.outward.clear()
                self.stream.begin(await asyncio.to_thread(known_secrets, filled=True))
                self.step = _Step(
                    started=time.monotonic(),
                    asked=self.quiet.asked,
                    input_tokens=event.input_tokens,
                    cached_tokens=event.cached_tokens,
                )
                self.quiet.acted = self.quiet.cutting = False
                # A message that came while the program waited for this reply is not in it.
                if self.quiet.held_since is None and any(one.whose == "owner" for one in self.pending):
                    await self._cut_reply()
            case BlockBegan() if self.step is not None:
                await self._block_began(self.step, event)
            case Delta() if self.step is not None:
                self.step.texts[event.index] = self.step.texts.get(event.index, "") + event.text
                # While the model's finish stands, the words of a step are never the run's answer (item 2574): with no
                # call after them they say the finish's answer again and the step shows none of them (item 1125); with
                # one, its step shows them as it ends. Streamed, the page drew them as the answer and took them back
                # at the step's end (run_mx7y7ruu_37d123: twice, 1,656 and 1,271 tokens, before the answer came).
                if event.kind == "text" and self.quiet.finished is not None:
                    return
                await self.stream(StreamDelta(kind=event.kind, text=event.text))
            case StepFinished() if self.step is not None:
                self.step.stop_reason = event.stop_reason or self.step.stop_reason
                self.step.output_tokens = event.output_tokens
            case StepClosed() if self.step is not None:
                closed: _Step = self.step
                await self._reply_closed(closed)
                self.step = None
                calls: int = list(closed.kinds.values()).count("tool")
                self.only_finish = calls == 1 and closed.tools == [FINISH_TOOL]
                await self._end_turn()

    async def step_ended(self, step: _Step) -> None:
        await self.stream.flush()
        if "tool" in step.kinds.values():
            await self.preparing(False)
        self.steps += 1
        self.finish = step.stop_reason
        self.last_input = step.input_tokens
        self.grown = self.grown or step.input_tokens < self.ceiling
        run_id: str = self.agent.run.id
        await self.runtime.store.add_run_tokens(run_id, step.input_tokens, step.output_tokens)
        await self.runtime.store.set_run_steps(run_id, self.steps)
        thinking: str = step.text("thinking")
        text: str = step.text("text")
        # The program's turn may end, after the finish it called, with a reply of its own that says the answer again in
        # other words: the finish's answer is the run's, and the chat showed both (the owner's screenshot of
        # 2026-11-11). A step that calls a tool after it is work, which clears the finish (``_watched_call``).
        shown: str = "" if self.quiet.finished is not None and not step.tools else text
        self.last_text = text.strip()
        if text.strip():
            self.answer = text.strip()
            # A plain reply after a dropped finish is kept with it (item 4104); words beside a call say what comes next.
            if self.quiet.dropped is not None and "tool" not in step.kinds.values():
                self.quiet.dropped = with_reply(self.quiet.dropped, self.last_text)
            if self.record is not None:
                self.record.history.append(assistant_message(text.strip(), None, ()))
        if self.record is not None and shown.strip():
            # The words the step shows, which the run's end may name as restated by its finish (item 3503).
            self.record.said = (self.steps, shown.strip())
        if self.record is not None and FINISH_TOOL in step.tools:
            self.record.beside = (self.steps, shown.strip()) if shown.strip() else None
        known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
        await self.emit(
            "assistant",
            {
                "step": self.steps,
                "text": redact_known(shown, known),
                "thinking": truncate_middle(redact_known(thinking, known), _THINKING_CHARS),
                "thinking_chars": len(thinking),
                "tool_calls": list(step.tools),
                "input_tokens": step.input_tokens,
                "output_tokens": step.output_tokens,
                "cached_tokens": step.cached_tokens,
                "seconds": round(time.monotonic() - step.started, 3),
                "finish": dot_finish(step.stop_reason),
                "plan_window": None if self.window is None else self.window.model_dump(mode="json"),
            },
            True,
        )
        # The step as a model call of the plan (item 2303), as the router records Dot's own: the plan's steps are
        # measured by Dot alone, which hands them no request of its own. Its tokens are the run's already (above).
        await self.emit(
            CALL_EVENT, call_event_data(plan_step_call(run_id, self.agent.run.model, step, time.monotonic())), True
        )
        self.quiet.asked = time.monotonic()
        if step.stop_reason == "tool_use":
            await self.keep_to_limits()

    async def _cut_turn(self, event: Result, by_dot: bool) -> bool:
        """A turn that was ended from outside, ``by_dot`` at the model's finish (item 4393): the run is over unless a
        message came meanwhile. Else it was ended for the owner's message, which starts the next turn (item 4313). Where
        the reply had just ended by itself, the turn that was cut is the message's own: the model is told to go on."""
        self.session_id = event.session_id or self.session_id
        if by_dot:
            return answered_all(self.taken, self.sent, self.taken_since_step)
        self.cuts -= 1
        if not self.pending:
            await self.send_outgoing([_Pending(text=_CUT_AMISS, images=(), keep=True, whose="dot", chat=0)])
        return False

    async def result(self, event: Result) -> bool:
        """A turn ended: the run is over once the program has taken in each message sent, whether into a turn of its own
        or folded into the one at work (one result then answers several)."""
        self.quiet.cutting = False
        if self.agent.run.speed == "fast" and event.fast_off:
            self.fast_off = event.fast_off
            log.warning("claude_code_fast_mode_off", run_id=self.agent.run.id, why=event.fast_off)
        by_dot, self.turn_ended = self.turn_ended, False
        if event.cut and (by_dot or self.cuts):
            return await self._cut_turn(event, by_dot)
        if event.is_error:
            context: JsonObject = {"run_id": self.agent.run.id, "subtype": event.subtype, "said": event.text[-2000:]}
            if limit_said(event.text) or (self.window is not None and window_refused(self.window)):
                resets_at: float | None = limit_resets(self.window, event.text)
                raise ClaudePlanLimitError(limit_message(self.window, resets_at), resets_at, context)
            if refusal_said(event.text):
                # Declined for what it says, the same message is declined again: a try of it would be too (item 1761).
                # The end starts as every refusal's does, so the run's page offers a restart on another model (item
                # 1889).
                raise ClaudeCodeRefused(
                    f"{PREFIX_MODEL_REFUSED} ({self.agent.run.model}): its provider declined the run's message, and "
                    f"asked again it declines it again: change the run's model or reword the task. Claude Code said: "
                    f"{event.text}",
                    {**context, "model": self.agent.run.model},
                )
            if signed_out_said(event.text):
                raise ClaudeCodeMissing(signed_out_message(event.text), context)
            raise ClaudeCodeBroke(f"Claude Code's session failed: {event.text or event.subtype}", context)
        if not self.inited:
            raise ClaudeCodeError(
                "Claude Code answered before it said what the model has, so Dot ended the run",
                {"run_id": self.agent.run.id},
            )
        self.session_id = event.session_id or self.session_id
        if event.text.strip():
            self.answer = event.text.strip()
            # The turn's own answer, which its last step may have left out of its words.
            self.last_text = event.text.strip()
        return answered_all(self.taken, self.sent, self.taken_since_step)

    @property
    def ending(self) -> bool:
        """Whether the run ends whatever its next step does: the model's finish stands, it was told its limit is
        reached, it is past it, or it was stopped."""
        return (
            self.quiet.finished is not None
            or self.told is not None
            or self.over is not None
            or self.agent.cancel.is_set()
        )

    @property
    def began_a_step(self) -> bool:
        """Whether the program at work has begun a step of its own: the model answered something in it."""
        return self.step is not None or self.steps > self.steps_before

    async def restart(self, stdin: asyncio.StreamWriter) -> list[_Pending]:
        """Go on with a new program in the same run (item 1581): what the cut one had of its own (its input, the
        messages it took in, the step it was in, what it said of the model's tools) is gone; what the run has is not
        (its steps, its answer so far, its session, its limits). The page drops the words of the step that was
        streaming, as it does for a step it sends back. Returns the messages the cut program had not taken in."""
        # ``waiting`` was never sent: it stays for the caller to merge or a brief or seed to absorb (item 4188).
        if self.step is not None:
            await self.stream(StreamDelta(kind="reset", text=""))
        lost: list[_Pending] = [one for one in self.pending if one.keep]
        self.pending = []
        self.stdin = stdin
        self.sent = self.taken = 0
        self.taken_since_step = False
        self.inited = False
        self.step = None
        self.cuts = 0
        self.only_finish = self.finish_read = self.turn_ended = False
        self.quiet.acted = self.quiet.cutting = False
        self.steps_before = self.steps
        self.quiet.outward.clear()
        self.quiet.heard = self.quiet.wrote = self.quiet.asked = time.monotonic()
        return lost

    async def keep_to_limits(self) -> None:
        """Read the run's limits after a step that the model goes on from, as the loop reads them between its steps
        (item 552): the first step that ends past one tells the model to stop and answer, and a run whose model still
        goes on after :data:`_LIMIT_GRACE_STEPS` more steps is over (``over``): it ends failed and the program is
        ended."""
        if self.limits is None:
            return
        if self.told is not None:
            self.since_told += 1
            if self.since_told >= _LIMIT_GRACE_STEPS:
                self.over = self.told
            return
        tokens: int = await self.runtime.store.family_tokens(self.agent.run.id)
        reached: LimitReached | None = limit_reached(self.limits, time.monotonic() - self.started, tokens)
        if reached is None:
            return
        self.told = reached
        log.info("claude_code_limit_reached", run_id=self.agent.run.id, spent=limit_spent(reached))
        await self.emit(LIMIT_EVENT, limit_event_data(reached), True)
        # Through the hold's gate (item 4288): a limit reached while held starts no turn of its own.
        await self.send_outgoing(
            [_Pending(text=_LIMIT_NOTE.format(spent=limit_spent(reached)), images=(), keep=True, whose="dot", chat=0)]
        )

    async def _next(self) -> _Item:
        """What comes next for the run; while the owner holds it, within ``[reactions] hold_minutes`` of the hold, past
        which it ends (:class:`RunHoldLapsed`), as a held run of Dot's own loop does."""
        resting_since: float | None = self.quiet.resting_since
        held_since: float | None = self.quiet.held_since
        if resting_since is None or held_since is None:
            return await self.queue.get()
        minutes: float = self.runtime.config.reactions.hold_minutes
        try:
            async with asyncio.timeout(max(minutes * 60.0 - (time.monotonic() - resting_since), 0.0)):
                return await self.queue.get()
        except TimeoutError:
            held_s: float = round(time.monotonic() - held_since, 1)
            await self.emit(HOLD_ENDED_EVENT, {"reason": "lapsed", "held_s": held_s}, True)
            raise RunHoldLapsed(hold_lapsed_text(minutes), {"run_id": self.agent.run.id, "held_s": held_s}) from None

    async def _mind_hold(self, sent: UserInput) -> None:
        """A ✋ of the owner holds the run (items 586 and 1076); what they write next, or their ✋ taken back, lets it
        go on, told to the pages as Dot's own loop tells them. A note about any other reaction changes nothing of
        that."""
        if sent.reaction == "hold" and self.quiet.held_since is None:
            self.quiet.held_since = time.monotonic()
            self.agent.inbox.holding = True
            await self.emit(HOLD_EVENT, {"step": self.steps}, True)
        elif sent.ends_hold() and self.quiet.held_since is not None:
            held_s: float = round(time.monotonic() - self.quiet.held_since, 1)
            self.quiet.held_since = None
            self.quiet.resting_since = None
            self.quiet.heard = time.monotonic()
            self.agent.inbox.holding = False
            reason: str = "released" if sent.reaction == "release" else "message"
            await self.emit(HOLD_ENDED_EVENT, {"reason": reason, "held_s": held_s}, True)

    async def steer(self, sent: UserInput) -> None:
        """The owner's message while the model works: kept in the chat and sent to the program, which reads it at once
        when its model writes (:meth:`_cut_reply`), else as the call at work ends."""
        self.unstored = sent
        was_held: bool = self.quiet.held_since is not None
        await self._mind_hold(sent)
        # Under a hold, a note of Dot's (4188) and a note about any other reaction (4288) wait, kept and read
        # when the work goes on; so does everything while the program has been sent nothing yet. The owner's
        # word, the first hold and its taking back go at once.
        waits: bool = self.quiet.held_since is not None and (
            sent.of_dot or (was_held and sent.reaction is not None) or self.sent == 0
        )
        # What comes after a finish (the owner's message, a note) goes on with the work: the run ends as the model's
        # next finish says, or with its last reply, not as the finish before it did (the pre-push review). A note
        # of Dot's that waits drops no finish and starts no turn; an asking reaction of the owner's (a 👎) that
        # waits behind a first message still reopens the work it will be read in (item 4188).
        if sent.reopens_work() and (not waits or not sent.of_dot):
            self.quiet.steered += 1
            if self.quiet.finished is not None:
                self.quiet.dropped = dropped_by_message(self.quiet.finished, self.quiet.dropped)
            self.quiet.finished = None
            if self.record is not None:
                self.record.nudges = 0
        if not waits:
            # Whatever is sent (a message, a note, a second ✋) starts a turn of the program's: it is at work, not
            # resting, so the hold's time stops and the silence counts from now (the pre-push review).
            self.quiet.resting_since = None
            self.quiet.heard = time.monotonic()
        runtime: Runtime = self.runtime
        run_id: str = self.agent.run.id
        note: Message = await message_with_attachments(
            runtime, self.agent.run.thread_id, run_id, sent.text, sent.files, self.vision
        )
        # As Dot's own loop takes it (item 902): one place for what a message does to the run's trust.
        self.agent.gate.take(sent)
        # What the session has before this message: its own calls so far (item 4061).
        self.heard = self.heard_now
        # To its end though the run is stopped meanwhile: a write under way commits though its waiter is cancelled.
        await uncancelled(self._keep_steer(sent, note))
        whose: _Whose = "owner" if sent.owners_own() else "report" if sent.is_report() else "dot"
        self.quiet.owner.sent(whose, sent.unasked())
        pictures: tuple[ImageData, ...] = await asyncio.to_thread(_images, sent.files, self.vision)
        # The chat's last message now: the session has heard the chat to here once it takes it in.
        # Under every word of theirs: which of them ends a reply is known only as the reply begins.
        words: str = f"{note.content}\n\n{_MEANWHILE}" if whose == "owner" else note.content
        going: _Pending = _Pending(text=words, images=pictures, keep=True, whose=whose, chat=self.length)
        if waits:
            self.waiting.append(going)
            return
        if whose == "owner":
            # Before the message, so that what is ended is never the turn that reads it.
            await self._cut_reply()
        # The owner's word, or the ✋ taken back, sends what waited first, in order (item 4188); what else of theirs
        # comes while held goes alone, and what waits waits still.
        going_out: list[_Pending] = [*self.take_waiting(), going] if self.quiet.held_since is None else [going]
        for index, message in enumerate(going_out):
            try:
                await self.send(message)
            except BaseException:
                # The attempted message is given back as not taken in; what was never attempted — the rest of
                # what waited and the owner's word itself — waits again, in order, so a continuation sends it
                # and, with none, ``seen`` stays short of it and the next run reads the owner's word.
                self.waiting = [*going_out[index + 1 :], *self.waiting]
                raise

    async def _keep_steer(self, sent: UserInput, note: Message) -> None:
        """Store ``note``, the message ``sent`` made, in the chat and in the run's record, and tell the pages of it."""
        if sent.pending_steer is None:
            await self.runtime.store.append_messages(self.agent.run.thread_id, [note])
        else:
            await self.runtime.store.append_messages(self.agent.run.thread_id, [note], pending_steer=sent.pending_steer)
        self.unstored = None
        if self.record is not None:
            self.record.history.append(note)
        self.added += 1
        await self.emit("steer", steer_event(sent, self.agent.gate.tainted), True)


def _turn_outcome(finished: FinishArgs | None, last_text: str, answer: str) -> RunOutcome:
    """The candidate outcome of the turn that just ended: its ``finish`` call's status, answer, needs and question
    count (item 2502), or ``done`` with the turn's reply (else the run's answer so far) when ``finish`` was not
    called."""
    if finished is None:
        # The reply that ended the turn is the answer, not an earlier step's words (the pre-push review).
        return RunOutcome(status="done", result=last_text or answer, needs="")
    return ended_as(finished, finished.answer)


def _hand_back_outcome(ended: RunOutcome, run: RunRecord, inbox_asks: bool) -> RunOutcome | None:
    """The handed-back end of a child run whose ``finish`` did not succeed when nothing waits in its inbox (items 2243
    and 2258): no plan reminder or goal check holds a finish that already says it did not get there."""
    if hands_back(ended, run) and not inbox_asks:
        return handed_back_end(ended)
    return None


def _open_plan_outcome(
    plan: PlanPayload,
    plan_reminders: int,
    stall_limit: int,
    has_checker: bool,
    plan_handed: bool,
    ledger: RunLedger,
) -> tuple[tuple[int, ...], RunOutcome | SendBack | None]:
    """The open step numbers of ``plan`` and what they do to the turn's end: send the model back while within
    ``stall_limit``, fail the run when no goal check will read them (or already did), or let the goal check see them."""
    unclosed: tuple[int, ...] = open_steps(plan.steps)
    if not unclosed:
        return (), None
    if plan_reminders < stall_limit:
        return unclosed, SendBack(note=plan_note(unclosed))
    if not has_checker or plan_handed:
        steps: str = ", ".join(str(number) for number in unclosed)
        stopped: str = stop_result(
            f"finish was called while plan step(s) {steps} were still open", ledger, plan_lines(plan)
        )
        return unclosed, RunOutcome(status="failed", result=stopped, needs="")
    return unclosed, None


def _checks_owed_outcomes(ended: RunOutcome, evidence_reminded: bool, told: LimitReached | None) -> bool:
    """Whether a successful end still has its one reminder budget to check for owed outcomes (item 2581): ``done``, not
    reminded yet, not past a run limit, and not waiting on the owner."""
    return (
        ended.status == "done"
        and not evidence_reminded
        and told is None
        and not waits_on_owner(ended.needs, ended.owner_questions)
    )


async def _settle_plan(follow: _Follow, record: _Record, stall_limit: int) -> tuple[tuple[int, ...], bool | None]:
    """Check the run's plan at the end of a turn: remind or fail when open steps hold the finish, else pass them on."""
    plan: PlanPayload = await current_plan(follow.agent)
    unclosed, decision = _open_plan_outcome(
        plan, record.plan_reminders, stall_limit, follow.checker is not None, record.plan_handed, record.ledger
    )
    if isinstance(decision, SendBack):
        record.plan_reminders += 1
        record.nudges = 0
        await follow.emit("plan_reminder", {"open_steps": list(unclosed)}, True)
        await follow.note(decision.note)
        return unclosed, False
    if isinstance(decision, RunOutcome):
        record.settled = decision
        return unclosed, True
    return unclosed, None


async def _settle_evidence(follow: _Follow, record: _Record, ended: RunOutcome) -> bool | None:
    """Hold a ``finish`` with success to the acts its record shows held (item 2096); ``None`` when none is open."""
    # A run told that its limit is reached is not sent back to look: it ends not verified at once.
    recorded: RunOutcome | SendBack | None = evidence_end(
        record.facts, ended, record.evidence_reminded or follow.told is not None
    )
    if isinstance(recorded, SendBack):
        record.evidence_reminded = True
        record.nudges = 0
        follow.quiet.finished = None
        await emit_evidence_reminder(follow.agent, record.facts)
        await follow.note(recorded.note)
        return False
    if isinstance(recorded, RunOutcome):
        if follow.agent.inbox.asks():
            # The owner sent something during this turn, such as the answer to a question the run left: the run reads
            # it before it ends, as Dot's own loop does (the pre-push review).
            return False
        record.settled = recorded
        return True
    return None


async def _settle_owed(follow: _Follow, record: _Record, ended: RunOutcome) -> bool | None:
    """Send a ``done`` finish back once when an outcome the owner's request owes is still missing (item 2581)."""
    if not _checks_owed_outcomes(ended, record.evidence_reminded, follow.told):
        return None
    undelivered: tuple[OwedCheck, ...] = await missing_of(follow.runtime.store, follow.agent.run.id)
    if not undelivered:
        return None
    record.evidence_reminded = True
    record.nudges = 0
    follow.quiet.finished = None
    await emit_outcome_reminder(follow.runtime.bus, follow.agent.run.id, undelivered)
    await follow.note(outcome_note(undelivered))
    return False


async def _settle_goal(follow: _Follow, record: _Record, ended: RunOutcome, unclosed: tuple[int, ...]) -> bool:
    """Settle the turn's end through ``asked_owner_end`` when goal mode is off, else through ``check_goal``."""
    if follow.checker is None:
        # Its inbox is drained as it arrives (_pump_inbox), so a hold could not wake on the answer (item 2888).
        record.settled = await asked_owner_end(follow.agent, ended, False)
        return True
    record.plan_handed = record.plan_handed or bool(unclosed)
    settled: RunOutcome | SendBack = await check_goal(
        follow.agent, follow.checker, record.history, record.goal, ended, record.sent_back, record.facts, False
    )
    if isinstance(settled, RunOutcome):
        record.settled = settled
        return True
    record.sent_back += 1
    record.nudges = 0
    # What the finish said is what the check did not accept: the run's end is the next one's.
    follow.quiet.finished = None
    await follow.note(settled.note)
    return False


def _images(files: tuple[StoredAttachment, ...], vision: bool) -> tuple[ImageData, ...]:
    """The pictures that go to the model with a message, for a model that sees; their description is in the message's
    text already for one that does not. Blocking."""
    if not vision:
        return ()
    return tuple(
        ImageData(media_type=file.media_type, data_b64=base64.b64encode(Path(file.path).read_bytes()).decode("ascii"))
        for file in files
        if file.kind == "image"
    )


async def _pump_lines(stream: asyncio.StreamReader, queue: asyncio.Queue[_Item], quiet: _Quiet) -> None:
    while True:
        try:
            raw: bytes = await stream.readline()
        except (ValueError, asyncio.LimitOverrunError) as error:
            queue.put_nowait(
                _Broke(ClaudeCodeError("Claude Code wrote a line longer than Dot reads", {"error": str(error)}))
            )
            return
        if not raw:
            queue.put_nowait(_Ended())
            return
        quiet.heard = quiet.wrote = time.monotonic()
        queue.put_nowait(raw.decode("utf-8", errors="replace"))


async def _pump_inbox(inbox: asyncio.Queue[UserInput], queue: asyncio.Queue[_Item]) -> None:
    while True:
        try:
            sent: UserInput = await inbox.get()
        except asyncio.QueueShutDown:
            return
        queue.put_nowait(sent)


async def _pump_stop(cancel: asyncio.Event, queue: asyncio.Queue[_Item]) -> None:
    await cancel.wait()
    queue.put_nowait(_Stopped())


async def _watch(quiet: _Quiet, silence_s: float, queue: asyncio.Queue[_Item]) -> None:
    """Tell the run once the program has been silent for ``silence_s`` with none of Dot's tools at work for it."""
    while True:
        await asyncio.sleep(_WATCH_EVERY_S)
        silent: float = time.monotonic() - quiet.heard
        if quiet.working == 0 and quiet.resting_since is None and silent > silence_s:
            queue.put_nowait(_Silent(seconds=silent))
            return


async def _end_program(process: asyncio.subprocess.Process) -> None:
    """End the program and everything it started: SIGTERM to its group, then, after :data:`_TERM_GRACE_S`, SIGKILL. A
    program still running is marked as ended by Dot (item 1580): its end is no cut and counts for no mass cut."""
    if process.returncode is None:
        mark_ended(process)
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGTERM)
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(_TERM_GRACE_S):
                await process.wait()
    kill_group(process.pid)
    forget_group(process.pid)
    if process.returncode is None:
        await process.wait()


async def _close_input(stdin: asyncio.StreamWriter) -> None:
    stdin.close()
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        await stdin.wait_closed()


@asynccontextmanager
async def _private_folder() -> AsyncIterator[Path]:
    """A folder of the run's own that only the owner reads, in Dot's home (which no run's command reads, item 1013),
    removed with all it holds as the block ends."""
    parent: Path = claude_code_dir() / "runs"
    await asyncio.to_thread(parent.mkdir, mode=_PRIVATE, parents=True, exist_ok=True)
    folder: Path = Path(await asyncio.to_thread(tempfile.mkdtemp, "", "run-", str(parent)))
    try:
        yield folder
    finally:
        await asyncio.to_thread(shutil.rmtree, folder, True)


def _checker_of(agent: AgentRun) -> GoalChecker | None:
    """The goal check of a goal-mode run (item 1694), as Dot's own loop makes it: the main model, then the standby
    ones; ``None`` outside goal mode."""
    runtime: Runtime = agent.runtime
    run: RunRecord = agent.run
    if not run.goal_mode:
        return None
    return goal_checker_for_run(
        runtime.router,
        runtime.main_model.current(),
        runtime.main_model.standby(),
        runtime.config.agent.model_call_timeout_s,
        f"{run.thread_id}:goal",
        run.id,
    )


async def _provider_of(runtime: Runtime, ref: ModelRef) -> ClaudeCodeProvider:
    provider: ChatProvider = await runtime.router.provider(ref.provider)
    if not isinstance(provider, ClaudeCodeProvider):
        raise ClaudeCodeError("the model's provider is not Claude Code", {"model": ref.label})
    return provider


async def _prompt_of(agent: AgentRun, door: Door, inputs: PromptInputs) -> str:
    """Dot's system prompt for the run (item 1691): the one Dot's own loop builds from ``inputs``, the owner's free
    mode as it stands, and what the harness changes of it."""
    runtime: Runtime = agent.runtime
    dot_prompt: str = build_system_prompt(inputs) + free_mode_line(runtime, agent.opening.picks.plan_first)
    return system_prompt(dot_prompt, door.name, [spec.name for spec in door.specs], runtime.workspace)


# What the owner is told of fast mode that ran off, by the program's reason (item 1014): measured on 2.1.318, a plan
# without extra usage runs it off, as fast mode is billed to extra usage.
_FAST_OFF_WORDS: dict[str, str] = {
    "extra_usage_disabled": "your Claude plan has no extra usage turned on, which fast mode is billed to (claude.ai "
    "settings, Usage)",
}


def fast_off_words(why: str) -> str:
    """The line said with a run's answer when fast mode was asked for and the program ran it off, for ``why``."""
    return f"Fast mode was off for this run: {_FAST_OFF_WORDS.get(why, why)}; it went at the standard speed."


# Claude's names of how a reply ended, as Dot's timeline names them (item 1016): a reply that stops to call a tool or
# ends its turn ended as it should, which the timeline reads from "tool_calls" and "stop"; any other (max_tokens,
# refusal) stays as Claude names it, and the timeline says the message ended early.
_DOT_FINISH: dict[str, str] = {
    "tool_use": "tool_calls",
    "end_turn": "stop",
    "stop_sequence": "stop",
    "pause_turn": "stop",
}


def dot_finish(stop_reason: str) -> str:
    """How a step of a Claude Code run ended, in Dot's words (:data:`_DOT_FINISH`): the timeline marks each step whose
    reply stopped for a tool call "ended early: tool_use" otherwise."""
    return _DOT_FINISH.get(stop_reason, stop_reason)


def run_effort(levels: tuple[Effort, ...], chosen: Effort | None, configured: Effort) -> Effort | None:
    """The level a run of the plan thinks at (item 1014): the run's own, else the configured default, rounded to the
    nearest of the levels Claude Code lists for the model (``levels``, item 1367; ``off`` and ``minimal`` to the
    lowest, ``max`` the highest), as Dot's own loop rounds a level to a model's
    (:func:`dotagent.llm.traits.effective_effort`); what the composer shows is what goes. ``None`` (no ``--effort``)
    for a model without levels."""
    return effective_effort(levels, configured if chosen is None else chosen)


def run_speed(ref: ModelRef, speed: Speed) -> Speed:
    """The speed a run asks the program for: fast only on a model with fast mode (:func:`offers_fast_mode`), as Dot's
    own loop asks it of a step, so a chat's fast speed carried to another model asks for none."""
    return speed if offers_fast_mode(ref) else "standard"


def answered_all(taken: int, sent: int, taken_since_step: bool) -> bool:
    """Whether a result answers every message sent: the program took each one in (``taken``, by
    ``--replay-user-messages``), and none was taken after the turn's last step began (``taken_since_step``). Measured
    on 2.1.318: a message sent while a tool worked was taken in and the next step of the same turn answered it, one
    result for both; one taken while the last step streamed waits for a turn of its own, which a step begins."""
    return taken >= sent and not taken_since_step


def seen_with_answer(heard: int, length: int) -> int:
    """What the chat's session has seen once the run's answer is added after the chat's first ``length`` messages, of
    which it took in the first ``heard`` (item 2434): the answer too, its own words, when it took in every message
    before it; else only those it took in, so that the chat's next run sends it the rest (with the answer, which it
    knows already)."""
    return length + 1 if heard >= length else heard


def ended_clean(over: LimitReached | None, finish: str) -> bool:
    """Whether a run ended clean, its program let exit by itself: not cut at the run's limits (``over``) and its last
    reply not cut at the model's output limit (``finish``), either of which ends the run failed (:func:`_outcome`).
    Which ends keep the chat's session is said at :func:`run_in_claude_code` (item 2434)."""
    return over is None and finish not in _CUT_SHORT


def _outcome(follow: _Follow, answer: str, run: RunRecord, finished: FinishArgs | None) -> RunOutcome:
    """How the run ends: failed when its limit was reached and the model went on regardless, and when its last reply
    was cut short at the model's output limit (item 552); else as the model's ``finished`` says (item 1076: done only
    when it succeeded, with what it needs from the owner; a part a run asked for and not reached is handed back to that
    run, item 2243), or, when it never called finish, done with its last answer."""
    if follow.over is not None:
        result: str = limit_result(follow.over, new_ledger(run.goal), "", answer)
        return RunOutcome(status="failed", result=result, needs="")
    if follow.finish in _CUT_SHORT:
        cut: str = f"{PREFIX_CUT_SHORT} and the run did not finish (the last one ended with '{follow.finish}')."
        return RunOutcome(status="failed", result=cut, needs="")
    settled: RunOutcome | None = None if follow.record is None else follow.record.settled
    restating: Restating = NOTHING_RESTATED if follow.record is None else follow.record.restating
    closing: str = follow.quiet.end_text(answer)
    said: str = (
        settled.result if settled is not None else closing
    ) or "Claude Code finished without a closing message."
    if follow.fast_off:
        said = f"{said}\n\n{fast_off_words(follow.fast_off)}"
    if settled is not None:
        # As the goal check, the plan's reminders or the nudges to finish settled it (item 1694), with all it carries
        # to the run's end: a goal the check found blocked (``goal_blocked``, which the owner's push tells) and what
        # validated a wait on the owner (item 2502). Only the words change, and the replies the finish restates are
        # named against them (item 3503), so the pages show the answer once.
        return with_restated(restating, settled.model_copy(update={"result": said}))
    dropped: DroppedFinish | None = follow.quiet.dropped
    chosen: FinishArgs | None = finished if finished is not None or dropped is None else dropped.finish
    if chosen is not None:
        ended: RunOutcome = ended_as(chosen, said)
        return with_restated(restating, handed_back_end(ended) if hands_back(ended, run) else ended)
    return RunOutcome(status="done", result=said, needs="")


async def _bounds_of(agent: AgentRun) -> frozenset[str] | None:
    """The tools a run of an agent whose tools are bounded may have (item 86), ``None`` when it is not bounded: the ones
    it names and the core ones, and those of the connected apps the owner opened to it (item 415, item 1022): picked for
    this message or an earlier one of its chat, as Dot's own loop opens them."""
    runtime: Runtime = agent.runtime
    bounded: frozenset[str] | None = await agent_tools(runtime, agent.run.agent_id)
    if bounded is None:
        return None
    picked_before: frozenset[str] = await runtime.store.picked_servers(agent.run.thread_id, PICKS_EVENT)
    return opened_bounds(bounded, owner_server_groups(agent.opening.picks, picked_before), runtime.registry.tools)


async def _agent_leaving_out(agent: AgentRun, bounds: frozenset[str] | None, missing: Sequence[str]) -> str | None:
    """The name of the agent whose own list of tools (``bounds``) leaves out one of the ``missing`` tools, ``None`` when
    the run's agent has no list or names them all: what leaves them out is then Dot's mode or Settings."""
    agent_id: str | None = agent.run.agent_id
    if bounds is None or agent_id is None or all(name in bounds for name in missing):
        return None
    return (await agent.runtime.store.get_agent(agent_id)).name


def opened_bounds(bounded: frozenset[str], opened: frozenset[str], names: Iterable[str]) -> frozenset[str]:
    """``bounded``, an agent's tools, with those of ``names`` in the groups ``opened`` to it by the owner's picks."""
    return bounded | frozenset(name for name in names if group_of(name) in opened)


async def _holds_steps(agent: AgentRun, resumed: ChatSession | None) -> bool:
    """Whether ``resumed``, the session the run goes on in, did the work of the run its opening's note goes on
    from (``handed_from``: a resumed run, or the owner's message after one that stopped or ended, item 4122): it
    took that run's message in, and that run was on the same model (item 4059). One begun in the middle of that run
    did not take its earlier steps (item 4187)."""
    if resumed is None or agent.opening.handed_from is None or resumed.run_id != agent.opening.handed_from:
        return False
    if resumed.begun_midrun:
        return False
    old: RunRecord = await agent.runtime.store.get_run(resumed.run_id)
    return old.model == agent.run.model


def _told_again(text: str, handed_from: str | None, told: bool, tools: Collection[str]) -> str:
    """``text`` with what a session that did not take that run's steps holds of them after it
    (:func:`steps_not_held_note`, item 4122), for a run whose opening goes on from another one (``handed_from``)
    and has not been ``told`` it already: its session holds those steps, or a new session within the run was
    already told. A run that holds every step reads ``text`` as it always has."""
    return f"{text}\n\n{steps_not_held_note(tools)}" if handed_from is not None and not told else text


async def _picked_opening(agent: AgentRun, ref: ModelRef) -> str:
    """The run's first message: the owner's words, then what they picked for it (item 1022), as Dot's own loop gives
    them: each picked skill's instructions and the connected apps (MCP servers) whose tools to use, which reach the
    program through the door. The manager refuses what Claude Code cannot take (Plan first) before the run starts."""
    runtime: Runtime = agent.runtime
    if agent.opening.picks == NO_PICKS:
        return agent.opening.text
    offered: tuple[Skill, ...] = tuple((await run_skills(runtime, agent.run)).skills)
    scaffold: Scaffold = scaffold_for(runtime.config.agent, await runtime.store.model_profile(ref.label, PROFILE_RUNS))
    return await opening_text(agent.opening, offered, scaffold.tool_output_chars, {})


async def _goal_of(agent: AgentRun, ref: ModelRef, held_steps: bool, vision: bool, tools: Collection[str]) -> Message:
    """The run's first message as the chat keeps it (:func:`_picked_opening`, with the files), and for a run whose
    session does not hold the steps of the run its opening goes on from, what it holds of them instead
    (:func:`_told_again`, item 4122); ``tools`` are the run's tools, which say what it can read back."""
    words: str = await _picked_opening(agent, ref)
    return await message_with_attachments(
        agent.runtime,
        agent.run.thread_id,
        agent.run.id,
        _told_again(words, agent.opening.handed_from, held_steps, tools),
        agent.opening.files,
        vision,
    )


@dataclass
class _Program:
    """One start of the ``claude`` program in a run: its process and input, the end of its error stream and the pumps of
    what it says and of its silence. ``continuing`` is whether it was started to go on after a cut (item 1581)."""

    process: asyncio.subprocess.Process
    stdin: asyncio.StreamWriter
    tail: asyncio.Task[str]
    pumps: tuple[asyncio.Task[None], ...]
    continuing: bool = False
    # Whether it is a new session that goes on in place of a cut one and is sent the run's brief (item 1581).
    fresh: bool = False
    # Whether it is the run's first program, started with ``--resume`` of the session the chat kept (item 2434).
    kept: bool = False


@dataclass(frozen=True)
class _Launch:
    """What starts the program of a run, and starts it again after a cut (item 1581)."""

    agent: AgentRun
    program: Path
    ref: ModelRef
    info: ModelInfo
    prompt_file: Path
    config_file: Path
    door: str
    folder: Path
    queue: asyncio.Queue[_Item]
    quiet: _Quiet
    silence_s: float

    async def start(self, resume: str | None, continuing: bool, fresh: bool = False) -> _Program:
        """Start the program in the session ``resume`` names, or in a new one when it is ``None``; ``fresh`` says it is
        the new session of a cut run, which is sent the run's brief."""
        run: RunRecord = self.agent.run
        runtime: Runtime = self.agent.runtime
        argv: tuple[str, ...] = claude_argv(
            str(self.program),
            self.ref.model,
            run_effort(self.info.efforts, run.effort, runtime.config.models.effort),
            run_speed(self.ref, run.speed),
            self.prompt_file,
            self.config_file,
            self.door,
            resume,
        )
        try:
            process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(runtime.workspace),
                env={**claude_env(runtime.program_env, self.folder), **SEARCH_ENV},
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
                limit=_LINE_LIMIT,
            )
        except OSError as error:
            raise ClaudeCodeError(
                "Claude Code could not be started", {"program": str(self.program), "error": str(error)}
            ) from error
        assert process.stdin is not None and process.stdout is not None and process.stderr is not None
        # Until :func:`_end_program`: a daemon that dies with the program at work leaves it to the next start.
        record_group(process.pid, run.id, "claude_code", f"Claude Code ({self.ref.model})")
        log.info(
            "claude_code_run_started",
            run_id=run.id,
            pid=process.pid,
            model=self.ref.model,
            resume=resume is not None,
            continuing=continuing,
        )
        return _Program(
            process=process,
            stdin=process.stdin,
            tail=asyncio.create_task(read_error_tail(process.stderr), name="claude-code-stderr"),
            pumps=(
                asyncio.create_task(_pump_lines(process.stdout, self.queue, self.quiet), name="claude-code-lines"),
                asyncio.create_task(_watch(self.quiet, self.silence_s, self.queue), name="claude-code-watch"),
            ),
            continuing=continuing,
            fresh=fresh,
            kept=resume is not None and not continuing,
        )


@asynccontextmanager
async def _storing(run_id: str, work: Coroutine[None, None, Message]) -> AsyncIterator[asyncio.Task[Message]]:
    """``work``, which finds a run's notes and stores them with the owner's message, beside the block that starts the
    program (item 4337): neither waits for the other. A block that fails still leaves the message in the chat; one that
    is stopped stops the work too."""
    stored: asyncio.Task[Message] = asyncio.create_task(work, name="claude-code-notes")
    try:
        yield stored
    except asyncio.CancelledError:
        stored.cancel()
        raise
    finally:
        (kept,) = await asyncio.gather(stored, return_exceptions=True)
        if isinstance(kept, Exception):
            # The block's own error, if it failed first, is the one that goes on.
            log.error("claude_code_message_not_stored", run_id=run_id, error_type=type(kept).__name__, error=str(kept))


async def _lacking(
    agent: AgentRun, bounds: frozenset[str] | None, lacking: tuple[str, ...], storing: Coroutine[None, None, Message]
) -> ClaudeCodeError:
    """The error of a run that lacks the tools ``lacking``; the owner's message stands in the chat all the same."""
    await storing
    run: RunRecord = agent.run
    return tools_not_given(lacking, run.mode, await _agent_leaving_out(agent, bounds, lacking), {"run_id": run.id})


async def _noted(stored: asyncio.Task[Message], program: _Program) -> Message:
    """What ``stored`` gives; when it fails or is stopped, ``program``, which was sent nothing yet, is let go."""
    try:
        return await stored
    except BaseException:
        await _retire(program)
        raise


async def _retire(program: _Program) -> None:
    """Let go of a program that was cut (item 1581): its pumps, its input, whose pipe is broken, and what is left of its
    group. Its error stream was read already (:func:`_cut_of`)."""
    for task in program.pumps:
        task.cancel()
    await asyncio.gather(*program.pumps, return_exceptions=True)
    await _close_input(program.stdin)
    await asyncio.shield(_end_program(program.process))
    program.tail.cancel()
    await asyncio.gather(program.tail, return_exceptions=True)


async def _pause(cancel: asyncio.Event, seconds: float, run_id: str) -> None:
    """Wait ``seconds`` before the program is started again (item 1581), which a Stop that comes meanwhile ends at once:
    the run then ends as stopped, never continued."""
    try:
        async with asyncio.timeout(seconds):
            await cancel.wait()
    except TimeoutError:
        return
    raise RunCancelled("the run was stopped", {"run_id": run_id})


def _drop_ended(queue: asyncio.Queue[_Item]) -> None:
    """Take out of the run's queue all that a program that is gone left in it, whether it was cut (item 1581), could
    not take its session up (item 2434) or was ended at a move (item 2634): its lines, its end and its silence, none of
    which the program that goes on said. A late result would end the run with the old answer, and a late echo would
    count one of the new program's messages as taken in (item 3753). The owner's messages, a stop and the error of a
    call wait where they are."""
    kept: list[_Item] = []
    while not queue.empty():
        item: _Item = queue.get_nowait()
        if not isinstance(item, str | _Ended | _Silent):
            kept.append(item)
    for item in kept:
        queue.put_nowait(item)


# How often a move looks whether the calls at work for the program it ended have ended (item 2634).
_CALLS_WAIT_S: float = 0.05


async def _calls_ended(quiet: _Quiet, cancel: asyncio.Event, run_id: str) -> None:
    """Wait until no call of Dot's tools is at work for the program Dot ended at a move (item 2634): one that the step
    it was dropped in began in the moment before its end runs to its end, so that the run's record holds it, with its
    result, before the seed is written from that record. A Stop meanwhile ends the run."""
    while quiet.working:
        if cancel.is_set():
            raise RunCancelled("the run was stopped", {"run_id": run_id})
        await asyncio.sleep(_CALLS_WAIT_S)


# What a new session that goes on in place of a cut one is told of it (item 1581): how many steps and calls of the run's
# record it is given, and how much of each.
_BRIEF_STEPS: int = 400
_BRIEF_CALLS: int = 40
_BRIEF_WORDS: int = 700
_BRIEF_LINE: int = 200


async def _what_was_done(runtime: Runtime, run_id: str, steers: Sequence[str]) -> str:
    """What the program that was cut had done, from Dot's record of the run, for the new session that goes on in its
    place when the cut one could not be resumed (item 1581): its first words, which are its plan, the last calls it made
    and how each ended, its last words, and what the owner wrote while it worked; without the keys Dot holds now, one
    saved while the run worked among them (item 4287), each masked before it is cut."""
    held: tuple[str, ...] = await held_keys()
    steps: list[EventRecord] = await runtime.store.events_of_kind(run_id, "assistant", _BRIEF_STEPS)
    if len(steps) == _BRIEF_STEPS:
        # Past the number read, the oldest are not among them, and the first words are the plan (the review).
        steps = await runtime.store.events_of_kind_after(run_id, "assistant", 0)
    calls: list[EventRecord] = await runtime.store.events_of_kind(run_id, "tool_result", _BRIEF_CALLS)
    said_words: Iterator[str] = (mask_known(str(event.data.get("text") or "").strip(), held) for event in steps)
    spoken: list[str] = [text for text in said_words if text]
    parts: list[str] = [
        "What the cut session had done, from Dot's record of this run (its steps are not in your session):"
    ]
    if spoken:
        parts.append(f'Its first words: "{truncate_middle(spoken[0], _BRIEF_WORDS)}"')
    if calls:
        lines: list[str] = []
        for call in calls:
            said: str = " ".join(mask_known(str(call.data.get("summary") or call.data.get("text") or ""), held).split())
            ended: str = "worked" if call.data.get("ok") is True else "failed"
            lines.append(f"- {call.data.get('tool')}: {truncate_middle(said, _BRIEF_LINE)} ({ended})")
        parts.append(f"Its last {len(calls)} calls, oldest first:\n" + "\n".join(lines))
    if len(spoken) > 1:
        parts.append(f'Its last words: "{truncate_middle(spoken[-1], _BRIEF_WORDS)}"')
    if steers:
        written: str = "\n".join(
            f"- {truncate_middle(mask_known(steer.strip(), held), _BRIEF_WORDS)}" for steer in steers
        )
        parts.append(f"What the owner wrote while it worked:\n{written}")
    return "\n\n".join(parts)


def _log_note_end(run_id: str, writing: asyncio.Task[SessionSummary | None]) -> None:
    if not writing.cancelled() and writing.exception() is not None:
        log.error("claude_code_note_ahead_crashed", run_id=run_id, exc_info=writing.exception())


@dataclass
class _Cuts:
    """How a run meets the cuts of its program (item 1581): the exits so far, how often it went on, and what it does
    about the next one."""

    agent: AgentRun
    follow: _Follow
    launch: _Launch
    allowed: int
    earlier: list[Message]
    opening: str
    pictures: tuple[ImageData, ...]
    # The run's record, and the note the session at work carries on (item 2634: the chat's, then the one a move wrote).
    record: _Record
    summary: SessionSummary | None
    exits: list[ProgramExit] = field(default_factory=list)
    continued: int = 0
    # Whether the program was cut after the model's finish: the run ends as the finish says, with nothing continued.
    at_finish: bool = False
    # The note of the next move, written while the run works (item 4290); ``None`` while none was begun.
    writing: asyncio.Task[SessionSummary | None] | None = None

    def carried(self) -> SessionSummary | None:
        """The note the chat's kept session carries on, counted in the chat's own messages. One a move wrote (item 2634)
        counts the run's record as well, which the chat does not keep as it is: it is said to cover the chat only up to
        the run, whose messages the next renewal tells after it (item 3753). ``None`` when that is no message."""
        if self.summary is None:
            return None
        covers: int = min(self.summary.covers, len(self.earlier))
        return self.summary.model_copy(update={"covers": covers}) if covers > 0 else None

    async def _whole(self) -> str:
        """The run's opening after the chat before it, as a new session is told both now: without the keys Dot holds at
        this moment, one saved since the run began among them (item 4287)."""
        config: ClaudeCodeConfig = self.agent.runtime.config.providers.claude_code
        tell: Teller = await teller(self.agent, config)
        return tell(mask_known(self.opening, await held_keys()), await shown_messages(self.earlier))

    def __post_init__(self) -> None:
        self.follow.nearing = self.write_ahead

    def write_ahead(self) -> None:
        """Begin the note of the move the session is near (item 4290), of the run as it stands, once a session."""
        if self.writing is None:
            run: RunRecord = self.agent.run
            messages: list[Message] = [*self.earlier, *self.record.history[1:]]
            writing = note_before_move(
                self.agent.runtime, run.id, run.thread_id, messages, self.summary, self.agent.gate.tainted
            )
            self.writing = asyncio.create_task(writing, name=f"note-before-move-{run.id}")
            self.writing.add_done_callback(partial(_log_note_end, run.id))

    async def _written_ahead(self) -> SessionSummary | None:
        """The note begun for the move that comes now, once it is there; ``None`` when none was begun or it failed, and
        the move writes it."""
        writing: asyncio.Task[SessionSummary | None] | None = self.writing
        if writing is None:
            return None
        await asyncio.wait({writing})
        self.writing = None
        return None if writing.exception() is not None else writing.result()

    def drop_ahead(self) -> None:
        """End the note being written for a move that does not come: the run ended, or its session was let go."""
        if self.writing is not None:
            self.writing.cancel()
            self.writing = None

    async def after(self, error: ClaudeCodeError, current: _Program) -> tuple[_Program, list[_Pending]] | None:
        """What the run does when ``error`` ended the program ``current`` before its result: the program that goes on,
        with what it is sent first, when the run is continued; ``None`` when the program was cut after the model's
        finish, which ends the run as the finish says; otherwise it raises: ``error`` with what the cuts were
        (``continued``, ``not_continued``, ``cuts``), or :class:`RunCancelled` when the run was stopped meanwhile, which
        wins over a cut. A program that was itself a continuation, or the first, which resumed the session the chat
        kept, and that fails before any step of its own with what says its session could not be taken up again is met
        with a new session (:meth:`_anew` for the first)."""
        follow: _Follow = self.follow
        run_id: str = self.agent.run.id
        fresh: bool
        refusal: str | None
        if isinstance(error, ClaudeCodeCut):
            program: ProgramExit = await _cut_of(follow, current)
            error.context.update(program.context())
            self.exits.append(program)
            if follow.quiet.finished is not None:
                self.at_finish = True
                return None
            if current.kept and not follow.began_a_step and resume_refused(program.stderr):
                return await self._anew(program.stderr, current)
            # A continuation that had not said what the model has could not take its session up. Nor has a new session
            # that never took in its brief (the run's goal, the chat, what was done) heard anything of the run: a resume
            # of it would go on from a plan it does not have, so the next one is a new session again.
            fresh = current.continuing and (not program.inited or (current.fresh and follow.taken == 0))
            refusal = why_not_continued(
                program=program,
                resumed=current.continuing,
                cancelled=self.agent.cancel.is_set(),
                outward_calls=tuple(follow.quiet.outward),
                continued=self.continued,
                allowed=self.allowed,
            )
        else:
            error.context["stderr"] = await _masked_stderr(current)
            if (
                isinstance(error, ClaudeCodeBroke)
                and current.kept
                and not follow.began_a_step
                and resume_refused(error.message)
            ):
                return await self._anew(await _masked(error.message), current)
            fresh = (
                isinstance(error, ClaudeCodeBroke)
                and current.continuing
                and not follow.began_a_step
                and resume_refused(error.message)
            )
            if not fresh:
                raise error
            program = ProgramExit(
                run_id=run_id,
                returncode=None,
                stderr=str(error.context["stderr"]),
                inited=follow.inited,
                steps=follow.steps,
                silent_s=round(time.monotonic() - follow.quiet.wrote, 1),
                session_id=follow.session_id,
                at=time.time(),
                said=await _masked(error.message),
            )
            self.exits.append(program)
            refusal = run_refusal(cancelled=self.agent.cancel.is_set(), continued=self.continued, allowed=self.allowed)
        if refusal is not None:
            if self.agent.cancel.is_set():
                raise RunCancelled("the run was stopped", {"run_id": run_id}) from error
            error.context["continued"] = self.continued
            error.context["not_continued"] = refusal
            if len(self.exits) > 1:
                error.context["cuts"] = [one.context() for one in self.exits]
            raise error
        return await self._go_on(program, current, fresh)

    async def _anew(self, said: str, current: _Program) -> tuple[_Program, list[_Pending]]:
        """The run's first program could not take up the session the chat kept (item 2434: Claude Code no longer has
        it, or refuses what it holds; ``said`` is what it said, masked): the run starts at once in a new session, sent
        the whole chat with the run's opening, as a chat that kept no session is. Not a cut: nothing is counted, waited
        for or told on the page. A message of the owner's the refused program took in is not sent again: it is the
        chat's, and the session's ``seen`` stays short of it, so the chat's next run sends it."""
        follow: _Follow = self.follow
        agent: AgentRun = self.agent
        if agent.cancel.is_set():
            raise RunCancelled("the run was stopped", {"run_id": agent.run.id})
        log.warning("claude_code_resume_refused", run_id=agent.run.id, session=follow.session_id, said=said)
        await _retire(current)
        _drop_ended(self.launch.queue)
        told: str = await self._whole()
        started: _Program = await self.launch.start(None, continuing=False)
        try:
            lost: list[_Pending] = await follow.restart(started.stdin)
        except BaseException:
            await asyncio.shield(_retire(started))
            raise
        waiting: list[_Pending] = follow.take_waiting()  # never sent, and ``whole`` below does not tell it
        # A message of the owner's the refused program took in is not sent again: the session stays short of it.
        follow.dropped = follow.added > sum(1 for one in [*lost, *waiting] if one.chat > follow.opened)
        # The new session has heard nothing until it takes the chat in.
        follow.session_id = ""
        follow.heard = 0
        follow.grown = False
        whole: _Pending = _Pending(
            text=told,
            images=self.pictures,
            keep=True,
            whose="dot",
            chat=follow.opened,
        )
        # The opening the refused program did not take in is ``whole`` now; what the owner sent since goes after it.
        return started, [whole, *(one for one in lost if one.chat != follow.opened), *waiting]

    async def move(self, full: _SessionFull, current: _Program) -> tuple[_Program, list[_Pending]]:
        """The run's session grew to the ceiling (``full``, item 2634): the program is ended before the step that
        began, and the run goes on in a new session, told the seed of :func:`dotagent.claude_code.renew.move_seed` (the
        chat's messages before the run and the run's own record, its plan, its open acts and its first message) as
        its first message. Not a cut: nothing is counted against ``continue_cut`` or waited for. The run's gate, plan,
        facts and record are its own and stay as they are. A note that cannot be written raises
        :class:`ClaudeCodeRenewalFailed` before a new program starts; the session at work stays the run's, its size
        the step's."""
        follow: _Follow = self.follow
        agent: AgentRun = self.agent
        runtime: Runtime = agent.runtime
        await _retire(current)
        await _calls_ended(follow.quiet, agent.cancel, agent.run.id)
        _drop_ended(self.launch.queue)
        # The step read its input before Dot ended it: it counts to the run's tokens and limits as any step does.
        await runtime.store.add_run_tokens(agent.run.id, full.tokens, 0)
        follow.last_input = full.tokens
        plan: PlanPayload = await current_plan(agent)
        ahead: SessionSummary | None = await self._written_ahead()
        renewal: Renewal = await move_seed(
            runtime,
            agent.run.id,
            agent.run.thread_id,
            [*self.earlier, *self.record.history[1:]],
            self.summary if ahead is None else ahead,
            agent.gate.tainted,
            full.tokens,
            plan_lines(plan) if plan.steps else "",
            open_act_lines(self.record.facts.open_acts),
            self.opening,
        )
        self.summary = renewal.summary
        data: JsonObject = {**renewal.event, "at_step": full.step}
        await follow.emit(RENEWED_EVENT, data, True)
        log.info("claude_code_session_moved", run_id=agent.run.id, session=follow.session_id, **data)
        started: _Program = await self.launch.start(None, continuing=False)
        try:
            lost: list[_Pending] = await follow.restart(started.stdin)
        except BaseException:
            await asyncio.shield(_retire(started))
            raise
        # What the ended program had not taken in is in the run's record, which the seed tells: none waits any more.
        for one in lost:
            follow.quiet.owner.taken(one.whose)
        follow.absorb_waiting()
        follow.session_id = ""
        follow.begun_midrun = True
        follow.dropped = False
        follow.heard = 0
        follow.grown = False
        follow.last_input = 0
        # The seed tells every message of the chat so far: once taken in, the new session has heard all of them.
        seed: _Pending = _Pending(text=renewal.seed, images=self.pictures, keep=True, whose="dot", chat=follow.length)
        return started, [seed]

    async def _go_on(self, program: ProgramExit, current: _Program, fresh: bool) -> tuple[_Program, list[_Pending]]:
        """Start the program again after ``program`` ended: in the session it had (told it was cut and to look at the
        real state), or in a new one when ``fresh``; the run's page gets its line."""
        follow: _Follow = self.follow
        agent: AgentRun = self.agent
        waited: float = continue_after_s(self.continued)
        await _retire(current)
        await _cut_waits(follow.quiet)
        _drop_ended(self.launch.queue)
        await _pause(agent.cancel, waited, agent.run.id)
        self.continued += 1
        started: _Program = await self.launch.start(None if fresh else follow.session_id, continuing=True, fresh=fresh)
        if fresh:
            self.drop_ahead()
            # A new session has heard nothing of the chat until it takes its brief in, which tells all of it.
            follow.begun_midrun = True
            follow.dropped = False
            follow.heard = 0
            follow.grown = False
        try:
            return started, await self._first_messages(program, started, fresh, waited)
        except BaseException:
            # A stop that comes before the run holds the new program (it is handed over when this returns): nobody else
            # would end it.
            await asyncio.shield(_retire(started))
            raise

    async def _first_messages(
        self, program: ProgramExit, started: _Program, fresh: bool, waited: float
    ) -> list[_Pending]:
        """The run takes the new program up (what it had of the cut one's is gone, the page is told) and what is sent
        it first: what the owner sent that the cut program never took in, as sent, then the note about the cut; or, for
        a new session, the run's brief."""
        agent: AgentRun = self.agent
        lost: list[_Pending] = await self.follow.restart(started.stdin)
        data: JsonObject = continued_event_data(program, self.continued, self.allowed, fresh, waited)
        log.warning("claude_code_run_continued", run_id=agent.run.id, **data)
        await self.follow.emit(CONTINUED_EVENT, data, True)
        note: str = continuation_note(program, fresh)
        if not fresh:
            return [*lost, *self.follow.take_waiting(), _Pending(text=note, images=(), keep=False, whose="dot", chat=0)]
        # A new session is told what the owner sent in its brief, a message of Dot's: none of theirs waits any more.
        for one in lost:
            self.follow.quiet.owner.taken(one.whose)
        self.follow.absorb_waiting()
        runtime: Runtime = agent.runtime
        sent: list[Message] = await runtime.store.load_messages(agent.run.thread_id, 0)
        steers: list[str] = [message.content for message in sent[len(self.earlier) + 2 :] if message.role == "user"]
        briefing: str = await _what_was_done(runtime, agent.run.id, steers)
        text: str = f"{await self._whole()}\n\n{briefing}\n\n{note}"
        # The brief tells the whole chat as it is now: once taken in, the new session has heard all of it.
        return [_Pending(text=text, images=self.pictures, keep=False, whose="dot", chat=len(sent))]


def starts_tainted(resumed: ChatSession | None, renewal: Renewal | None, own_words: bool) -> bool:
    """Whether a run starts tainted from the chat's session: its renewal's seed holds untrusted content (item 2474), or
    the session it resumes does (item 2434), and no word of the owner's starts this run (``own_words``)."""
    if renewal is not None:
        return renewal.tainted and not own_words
    return resumes_tainted(resumed, own_words)


def _note_told(resumed: ChatSession | None, renewal: Renewal | None) -> SessionSummary | None:
    """The note of the chat a run's session begins with: the one it was renewed with, or the one the session it resumes
    carries on."""
    if renewal is not None:
        return renewal.summary
    return None if resumed is None else resumed.summary


def first_text(
    opening: str, earlier: list[Message], resumed: ChatSession | None, renewal: Renewal | None, tell: Teller
) -> str:
    """The text of a run's first message to the program: its renewal's seed before ``opening`` (item 2474), or
    ``opening`` after what the resumed session has not heard of the chat (``tell``, :func:`teller`)."""
    if renewal is not None:
        return seeded(renewal.seed, opening)
    return tell(opening, earlier[0 if resumed is None else resumed.seen :])


def kept_session(
    follow: _Follow | None,
    *,
    shares_session: bool,
    resumed: ChatSession | None,
    summary: SessionSummary | None,
    tainted: bool,
    stopped: bool,
    answered: bool,
    run_id: str,
) -> ChatSession | None:
    """The :class:`ChatSession` a run that ended, stopped or met the plan's limit keeps for the chat's next run (item
    2434), or ``None`` when the run does not share the chat's session, never took a message into a session, or ended
    cut short. ``answered`` says the run's closing answer was stored in the chat; ``run_id`` is the run's."""
    if (
        follow is None
        or not shares_session
        or not follow.session_id
        or not follow.heard
        or (not stopped and follow.finish in _CUT_SHORT)
    ):
        return None
    heard: int = follow.heard_now
    seen: int = seen_with_answer(heard, follow.length) if answered else heard
    # A session that took nothing of this run in is still the one of the run before.
    before: ChatSession | None = resumed if resumed is not None and heard == resumed.seen else None
    return ChatSession(
        session_id=follow.session_id,
        run_id=run_id if before is None else before.run_id,
        begun_midrun=follow.begun_midrun if before is None else before.begun_midrun,
        seen=seen,
        stopped=stopped,
        tainted=tainted,
        tokens=session_size(follow.last_input, follow.steps, resumed),
        summary=summary,
    )


def _untouched_at_limit(error: BaseException, follow: _Follow | None, resumed: ChatSession | None) -> bool:
    """Whether the plan's limit (``error``) came before the session at work took anything in, the run's first one or one
    started within it (a move, a refused resume, a cut): the file the chat keeps is as true as it was, and stays."""
    if not isinstance(error, ClaudePlanLimitError) or follow is None:
        return False
    return follow.heard == 0 or (resumed is not None and follow.heard == resumed.seen)


async def _stays_at_limit(
    error: BaseException, follow: _Follow | None, resumed: ChatSession | None, agent: AgentRun, chat: ChatSession | None
) -> bool:
    """Whether the chat's file, which holds ``chat``, stays as it was (:func:`_untouched_at_limit`). The session it
    names may hold what ``agent``'s run read before a new one began: it is marked then, so that the run that goes on by
    itself after the reset does not take it for a clean one (item 4155)."""
    if not _untouched_at_limit(error, follow, resumed):
        return False
    if chat is not None and agent.gate.tainted and not chat.tainted:
        marked_chat: ChatSession = chat.model_copy(update={"tainted": True})
        await asyncio.to_thread(write_chat, chat_path(agent.run.thread_id), marked_chat)
    return True


async def _write_marked(store: Store, thread_id: str, session: ChatSession) -> None:
    """Keep ``session`` for the chat ``thread_id``, its places marked in the chat as it is stored (item 4060)."""
    messages: list[Message] = await store.load_messages(thread_id, 0)
    await asyncio.to_thread(write_chat, chat_path(thread_id), marked(session, messages))


async def _write_whole(store: Store, thread_id: str, session: ChatSession) -> None:
    """:func:`_write_marked` to its end: a cancel that comes meanwhile waits for the write, so that the file is whole
    and nothing forgets the chat while it is written."""
    writing: asyncio.Future[None] = asyncio.ensure_future(_write_marked(store, thread_id, session))
    try:
        await asyncio.shield(writing)
    except asyncio.CancelledError:
        await writing
        raise


def _answered(
    agent: AgentRun, follow: _Follow, clean: bool, session: ChatSession | None, config: ClaudeCodeConfig
) -> None:
    """Log the end of ``agent``'s run, which answered. When the ``session`` it keeps is too long to be resumed, the
    chat's next run starts a new one from a note of the chat, whatever that run is: the note is begun now (item
    4275), but for a run of a ``dotx`` command, whose process ends with it."""
    run: RunRecord = agent.run
    log.info(
        "claude_code_run_ended",
        run_id=run.id,
        session=follow.session_id,
        steps=follow.steps,
        clean=clean,
        session_tokens=follow.last_input,
    )
    if session is not None and renewal_due(session, config.renew_tokens) and run.source != CLI_SOURCE:
        path: Path = chat_path(run.thread_id)
        agent.runtime.notes_ahead.start(
            run.thread_id, partial(write_note_ahead, agent.runtime, run.id, run.thread_id, path)
        )


async def _emit_opening(agent: AgentRun) -> None:
    """Emit the opening events of ``agent``'s run before its model is looked up: the run it resumes (item 1076) with
    its plan (item 1693), and its attached files."""
    runtime: Runtime = agent.runtime
    run_id: str = agent.run.id
    if agent.opening.resumed is not None:
        await runtime.bus.emit(run_id, RESUMED_EVENT, resumed_event_data(agent.opening.resumed), True)
        if agent.opening.resumed.plan.steps:
            await runtime.bus.emit(run_id, PLAN_EVENT, plan_event_data(agent.opening.resumed.plan), True)
    if agent.opening.files:
        await runtime.bus.emit(run_id, ATTACHMENTS_EVENT, {"files": attachment_summary(agent.opening.files)}, True)


async def _prepare_session(
    agent: AgentRun,
    config: ClaudeCodeConfig,
    earlier: list[Message],
) -> tuple[ChatSession | None, ChatSession | None, Renewal | None, Teller, list[Message]]:
    """Read the chat's kept session when ``agent``'s run shares it (not a helper, item 2475), renew it when it reached
    ``[providers.claude_code] renew_tokens`` (item 2474), and taint ``agent.gate`` when the session or the renewal
    carries untrusted content. Also how a session is told what it has not heard, and the chat's messages ``earlier`` as
    it is told them, without the keys Dot holds, one saved since among them (item 4287): what the kept session had heard
    is looked up in the chat as it is stored."""
    runtime: Runtime = agent.runtime
    run: RunRecord = agent.run
    tell: Teller = await teller(agent, config)
    shown: list[Message] = await shown_messages(earlier)
    shares: bool = run.parent_run_id is None
    if shares:
        await runtime.notes_ahead.settled(run.thread_id)
    chat: ChatSession | None = await asyncio.to_thread(read_chat, chat_path(run.thread_id)) if shares else None
    found: ChatSession | None = None if chat is None else placed(chat, earlier)
    if chat is not None and found is None:
        # What it saw last is gone from the chat (item 4060): a new session, told the whole chat. The kept one's
        # marks of a stop and of what it read stand.
        log.info("claude_code_session_place_lost", run_id=run.id, session=chat.session_id, seen=chat.seen)
        if starts_tainted(chat, None, owners_words(run)):
            agent.gate.taint()
        return chat, None, None, tell, shown
    chat = found
    renewal: Renewal | None = None
    if chat is not None and renewal_due(chat, config.renew_tokens):
        renewal = await renew(runtime, run.id, run.thread_id, chat, earlier)
        await runtime.bus.emit(run.id, RENEWED_EVENT, renewal.event, True)
        log.info("claude_code_session_renewed", run_id=run.id, session=chat.session_id, **renewal.event)
    resumed: ChatSession | None = chat if renewal is None else None
    if starts_tainted(resumed, renewal, owners_words(run)):
        agent.gate.taint()
    return chat, resumed, renewal, tell, shown


async def _run_until_answer(
    agent: AgentRun,
    follow: _Follow,
    cuts: _Cuts,
    current: _Program,
    first: _Pending,
) -> tuple[str, bool]:
    """Send ``first`` to ``current``, follow the program across continuations and session moves until it answers, and
    clean up its pumps, unread messages, process group and permissions as the block ends."""
    pumps: tuple[asyncio.Task[None], ...] = (
        asyncio.create_task(_pump_inbox(agent.inbox, follow.queue), name="claude-code-inbox"),
        asyncio.create_task(_pump_stop(agent.cancel, follow.queue), name="claude-code-stop"),
    )
    try:
        outgoing: list[_Pending] = [first]
        # A program that is cut goes on in place (item 1581): the same run, the same session, the same events.
        while True:
            try:
                await follow.send_outgoing(outgoing)
                answer: str = await follow.follow()
                break
            except _SessionFull as full:
                # The session grew to the ceiling within the run (item 2634): it goes on in a new one.
                current, outgoing = await cuts.move(full, current)
            except ClaudeCodeError as error:
                gone: tuple[_Program, list[_Pending]] | None = await cuts.after(error, current)
                if gone is None:
                    answer = follow.answer
                    break
                current, outgoing = gone
        clean: bool = ended_clean(follow.over, follow.finish) and not cuts.at_finish
        await _close_input(current.stdin)
        if clean:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(_EXIT_WAIT_S):
                    await current.process.wait()
        return answer, clean
    finally:
        cuts.drop_ahead()
        for task in (*pumps, *current.pumps):
            task.cancel()
        await asyncio.gather(*pumps, *current.pumps, return_exceptions=True)
        return_unread(follow.unstored, follow.queue, agent.inbox)
        await asyncio.shield(_end_program(current.process))
        await _cut_waits(follow.quiet)
        current.tail.cancel()
        await asyncio.gather(current.tail, return_exceptions=True)
        await let_go(agent.runtime, agent.run.id, ())


async def run_in_claude_code(agent: AgentRun) -> RunOutcome:
    """Run ``agent``'s run in Claude Code on the owner's plan (module docstring)."""
    started: float = time.monotonic()
    runtime: Runtime = agent.runtime
    run = agent.run
    await _emit_opening(agent)
    ref: ModelRef = parse_model_ref(run.model)
    provider: ClaudeCodeProvider = await _provider_of(runtime, ref)
    program: Path = await provider.program()
    info: ModelInfo = await provider.model_info(ref.model)
    earlier: list[Message] = await runtime.store.load_messages(run.thread_id, 0)
    # What the message came with stands under it at once, as in Dot's own loop (item 967).
    if agent.opening.picks != NO_PICKS:
        await runtime.bus.emit(run.id, PICKS_EVENT, picks_event_data(agent.opening.picks), True)
    bounds: frozenset[str] | None = await _bounds_of(agent)
    tools: ToolRegistry = await withheld_out(runtime, run, door_tools(runtime.registry, run, bounds))
    needed: tuple[str, ...] = tools_needed(
        (tool.spec.name for tool in tools_for_mode(runtime.registry, run.mode)), run.goal, run.source
    )
    queue: asyncio.Queue[_Item] = asyncio.Queue()
    quiet: _Quiet = _Quiet(heard=time.monotonic(), queue=queue)
    # A run another run handed its work to (a helper, the work an agent is given) works in a session of its
    # own, told the chat with its first message: it never resumes, keeps or lets go of the chat's session, which holds
    # the work of the runs before it (item 2475: a helper that resumed its agent's chat began at 332k).
    shares_session: bool = run.parent_run_id is None
    chat, resumed, renewal, tell, earlier = await _prepare_session(agent, provider.config, earlier)
    # The notes the session the run goes on in heard, read from the messages it took in whole, as Dot's own loop reads
    # what its context carries (``handed_note_ids``); what the chat said on other models since may come cut short
    # (``tell``), and a new session has heard none (the pre-push reviews of item 1055).
    heard: list[Message] = [] if resumed is None else earlier[: resumed.seen]
    carried: str = "\n".join(message.content for message in heard if message.role == "user")
    held_steps: bool = await _holds_steps(agent, resumed)
    goal: Message = await _goal_of(agent, ref, held_steps, info.vision, tools.tools)
    # What the goal check and the lessons read of the run, as Dot's own loop keeps it (item 1694).
    record: _Record = _Record(goal=goal, history=[goal], facts=new_facts(), ledger=new_ledger(run.goal))
    door, calls = await _door_of(agent, ref, tools, quiet, record, info.vision)
    # The notes go after the owner's words as a message of their own, as Dot's own loop stores them, so that no one
    # reads them as the owner's (a group chat's members read the lead's chat); the program gets both in one message.
    facts: PromptFacts = await prompt_facts(agent, ref, frozenset(tools.tools))
    inputs: PromptInputs = await run_prompt_inputs(agent, facts, door.specs)
    prompt: str = await _prompt_of(agent, door, inputs)
    # Before the program starts (item 1400): what Dot itself left out of the run's tools is known already. Outside the
    # try below, whose end lets the chat's session go: the program never touched it.
    lacking: tuple[str, ...] = missing_tools(needed, tools.tools)
    if lacking:
        raise await _lacking(agent, bounds, lacking, store_start(agent, goal, carried, inputs, turn_skills(facts)))
    # Which ends keep the chat's session for its next run, with what it heard of the chat (``seen``, item 2434):
    # - an end with an answer (clean, cut at the run's limits, a program cut after the model's finish) keeps it;
    # - a stop (the owner's, the emergency stop, the daemon's, a hold that lapsed) keeps it too, marked ``stopped``:
    #   the session holds the stopped run's goal and every step it took, and the next run is told the goal is no longer
    #   in force (:func:`after_stop`) rather than rediscovering the work in a new session;
    # - the plan's usage limit keeps it too (item 4059), not marked as stopped, so the work is not done again;
    # - a reply cut at the model's output limit lets it go, as its last reply is broken, and so does any other error
    #   (the session failed, a tool Dot refused at the start...): the next run starts a new session, which hears the
    #   chat with its first message.
    # ``seen`` counts only the messages the session took in, so a resumed session never hears one twice.
    kept: bool = False
    # The note of the chat the session carries on (item 2474): the one it was renewed with now, or the one the resumed
    # session was, until a renewal writes another.
    summary: SessionSummary | None = _note_told(resumed, renewal)
    # The run's following of the program, once it has one: a stop that comes before has no session to keep.
    following: _Follow | None = None
    # And its cuts and moves, which hold the note the session at work carries on once a move wrote one (item 3753).
    moving: _Cuts | None = None
    try:
        async with (
            _storing(run.id, store_start(agent, goal, carried, inputs, turn_skills(facts))) as stored,
            provider.bridge.opened(door) as url,
            _private_folder() as folder,
        ):
            config_file: Path = await asyncio.to_thread(write_mcp_config, folder, mcp_config(door, url))
            prompt_file: Path = await asyncio.to_thread(write_prompt, folder, prompt)
            launch: _Launch = _Launch(
                agent=agent,
                program=program,
                ref=ref,
                info=info,
                prompt_file=prompt_file,
                config_file=config_file,
                door=door.name,
                folder=folder,
                queue=queue,
                quiet=quiet,
                silence_s=provider.config.silence_s,
            )
            pictures: tuple[ImageData, ...] = await asyncio.to_thread(_images, agent.opening.files, info.vision)
            current: _Program = await launch.start(None if resumed is None else resumed.session_id, continuing=False)
            noted: Message = await _noted(stored, current)
            follow: _Follow = _Follow(
                agent=agent,
                stdin=current.stdin,
                door=door.name,
                vision=info.vision,
                queue=queue,
                started=started,
                limits=limits_of(runtime.config.agent, run.mode),
                quiet=quiet,
                calls=calls,
                ceiling=provider.config.run_ceiling_tokens,
                needed=needed,
                record=record,
                checker=_checker_of(agent),
                session_id="" if resumed is None else resumed.session_id,
                heard=0 if resumed is None else resumed.seen,
                opened=len(earlier) + 2,
            )
            following = follow
            opening: str = after_stop(f"{goal.content}\n\n{noted.content}", chat)
            moving = cuts = _Cuts(
                agent=agent,
                follow=follow,
                launch=launch,
                allowed=provider.config.continue_cut,
                earlier=earlier,
                # What a new session is sent (a refused resume, a cut, a move) holds none of those steps either way.
                opening=_told_again(opening, agent.opening.handed_from, not held_steps, tools.tools),
                pictures=pictures,
                record=record,
                summary=summary,
            )
            first: _Pending = _Pending(
                text=first_text(opening, earlier, resumed, renewal, tell),
                images=pictures,
                keep=True,
                whose="dot",
                chat=follow.opened,
            )
            answer, clean = await _run_until_answer(agent, follow, cuts, current, first)
        # The chat keeps the run's answer, its finish's when it called one (the pre-push review: the reply after a
        # finish is often empty, and a later run read nothing of the answer).
        closing: str = quiet.end_text(answer)
        await runtime.store.append_messages(run.thread_id, [assistant_message(closing, None, ())])
        session: ChatSession | None = kept_session(
            follow,
            shares_session=shares_session,
            resumed=resumed,
            summary=summary if moving is None else moving.carried(),
            tainted=agent.gate.tainted,
            stopped=False,
            answered=True,
            run_id=run.id,
        )
        if session is not None:
            await _write_marked(runtime.store, run.thread_id, session)
            kept = True
    except (RunCancelled, asyncio.CancelledError, ClaudeCodeRenewalFailed, ClaudePlanLimitError) as error:
        # Stopped (a Stop sets the run's cancel and cancels its task, so either may come): the program is ended already
        # (the ``finally`` above), and its session holds what it took in. So is one whose session grew to the ceiling
        # and whose note could not be written (item 2634): its session is kept as a stopped run's, at the size it
        # reached, so that the next message starts it anew from a note, which is tried again then. Neither it nor a
        # new session with less of the run stands in for the note now. The plan's limit (item 4059) keeps it too, not
        # as stopped.
        kept = kept or await _stays_at_limit(error, following, resumed, agent, chat)
        ended: ChatSession | None = kept_session(
            None if kept else following,
            shares_session=shares_session,
            resumed=resumed,
            summary=summary if moving is None else moving.carried(),
            tainted=agent.gate.tainted,
            stopped=not isinstance(error, ClaudePlanLimitError),
            answered=False,
            run_id=run.id,
        )
        if ended is not None:
            try:
                await _write_whole(runtime.store, run.thread_id, ended)
            except asyncio.CancelledError:
                kept = True  # written all the same
                raise
            kept = True
            log.info(
                "claude_code_session_kept_unanswered",
                run_id=run.id,
                session=ended.session_id,
                seen=ended.seen,
                plan_limit=isinstance(error, ClaudePlanLimitError),
            )
        raise
    finally:
        # A run that ended before its program took anything in (a stop or a failure while it started) never touched the
        # kept session: it stays for the next run.
        if chat is not None and not kept and following is not None:
            await asyncio.to_thread(forget_chat, run.thread_id)
    _answered(agent, follow, clean, session, provider.config)
    # Its lessons are drawn as a run of Dot's own loop's are (item 1694), from the record of its calls.
    return _outcome(follow, answer, run, quiet.finished)


async def _stderr_now(tail: asyncio.Task[str], process: asyncio.subprocess.Process) -> str:
    """What the program wrote to its error stream, once it ended (it is ended first, so that the stream closes)."""
    await asyncio.shield(_end_program(process))
    try:
        async with asyncio.timeout(_EXIT_WAIT_S):
            return await asyncio.shield(tail)
    except TimeoutError:
        return ""


async def _masked(text: str) -> str:
    """``text`` of a program that ended, what it printed or said, masked as everything Dot logs or stores is (items 1580
    and 1581): a program may print a key in the words of its failure, and the event of a continuation carries them."""
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    return redact_known(text, known)


async def _masked_stderr(current: _Program) -> str:
    """What the program wrote to its error stream, once it ended (:func:`_stderr_now`), masked (:func:`_masked`)."""
    return await _masked(await _stderr_now(current.tail, current.process))


async def _cut_of(follow: _Follow, current: _Program) -> ProgramExit:
    """How the program ended that ended before its result (item 1580): its exit code, which it is given a moment to have
    (:func:`exit_seen`; a program still running then is one Dot ends itself, with no exit of its own to report), the
    end of its error stream, whether it had said what the model has, the steps it took and the seconds since its last
    line. One log line says it (``claude_code_program_cut``), and a program that ended by itself is counted for a mass
    cut (``claude_code_programs_ended_together``), unless Dot had ended it already."""
    silent_s: float = round(time.monotonic() - follow.quiet.wrote, 1)
    returncode: int | None = await exit_seen(current.process)
    ours: bool = ended_by_dot(current.process)
    stderr: str = await _masked_stderr(current)
    program: ProgramExit = ProgramExit(
        run_id=follow.agent.run.id,
        returncode=returncode,
        stderr=stderr,
        inited=follow.inited,
        steps=follow.steps,
        silent_s=silent_s,
        session_id=follow.session_id,
        at=time.time(),
    )
    note_cut(program, ours)
    return program
