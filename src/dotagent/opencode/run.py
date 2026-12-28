"""A run on one of Zen's free models (item 283). The run goes whole to OpenCode's own agent (:mod:`dotagent.opencode.
server`), in the OpenCode session of its chat, which the agent keeps from run to run; what was said in the chat on other
models since the session last saw it comes with the run's first message. Dot shows what the agent does as its own runs
show theirs: the model's text and thinking as they come, each tool call and its result, each step with its tokens. Each
permission the agent asks for is decided as a tool of Dot's own is (:meth:`dotagent.agent.gate.RunGate.authorize`): by
the owner's rules and preset, the main model or the owner, as the run's approval mode says; a refusal tells the agent
why, and it goes on. The owner's messages go to the agent while it works, and a stop of the run stops it. The run ends
done with the agent's last answer once the agent has nothing left to do, and failed when its session fails, when its
last reply was cut short (the model's output limit), when its session says nothing for ``[providers.opencode]
silence_s`` while no tool works for it and no permission waits on the owner (item 1940), and when it goes on past the
run's limits (``run_max_minutes``, ``run_max_tokens``), which it is told of once; the time limit is kept by the clock
too, so a session that hangs mid-step ends :data:`_LIMIT_GRACE_S` after it was told.

The agent has Dot's own tools besides its own (item 284): every one a run on Claude Code gets but those of what
OpenCode's own tools do (:data:`OPENCODE_OWN`, item 1720), served by Dot's bridge (:mod:`dotagent.opencode.bridge`) at
the chat's door while the run works. Its commands run with Dot's ``shell`` there, as OpenCode's own shell is not given
to it (item 3824). A call of one runs as a call of Dot's own loop (:func:`dotagent.agent.executor.execute_calls`: the
run's gate, the tool's time limit, the run's timeline under the tool's own name), and the session keeps to its own
chat's door.

Since item 1695 the agent is told Dot's own system prompt, as instructions of its session after OpenCode's own
(:func:`instruction_entries`; Zen's free tier answered with them, measured 2026-12-22, OpenCode 2.6.4), then which of
OpenCode's tools stand for Dot's; its first message carries how the run was started, the notes recalled for it and the
skills that fit its goal; it keeps Dot's plan and ends with Dot's finish, which the run ends as. A run here has none of
the rest of what Dot's own runs bring (the goal check of a finish, the lessons drawn from a record of the run, and
playbooks).
"""

import asyncio
import json
import re
import secrets
import time
from collections.abc import AsyncIterator, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from os.path import normpath
from pathlib import Path
from urllib.parse import urlsplit

from dotagent.agent.attachments import (
    ATTACHMENTS_EVENT,
    StoredAttachment,
    UserInput,
    attachment_summary,
    message_with_attachments,
    return_unread,
    steer_event,
)
from dotagent.agent.authorization import Authorization, StepDecision
from dotagent.agent.continuity import new_ledger
from dotagent.agent.dropped_finish import (
    DroppedFinish,
    after_work,
    dropped_by_message,
    dropped_outcome,
    ended_as,
    with_reply,
)
from dotagent.agent.gate import masked_action
from dotagent.agent.handover import (
    ChatCalls,
    ChatSession,
    after_stop,
    agent_tools,
    bridged_call,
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
    AgentRun,
    PromptFacts,
    RunOutcome,
    SendBack,
    asked_owner_end,
    free_mode_line,
    handed_back_end,
    hands_back,
    owners_words,
    run_prompt_inputs,
    turn_skills,
    uncalled_finish,
)
from dotagent.agent.narration import SameCall, opencode_call, tell_call
from dotagent.agent.plan import PLAN_EVENT, plan_event_data
from dotagent.agent.prompt import PromptInputs, PromptSection, prompt_sections
from dotagent.agent.resume import RESUMED_EVENT, resumed_event_data, steps_not_held_note
from dotagent.agent.streammask import STREAM_WINDOW_S, StreamMask, delta_event, said_in_harness
from dotagent.browser.safety import UrlVerdict, browser_host, check_url, host_matches, url_flags
from dotagent.browser.snapshot import fence_untrusted
from dotagent.claude_code.renew import Teller, shown_messages, teller
from dotagent.core.cancel import uncancelled
from dotagent.core.errors import (
    ApprovalRejected,
    HandedOff,
    JsonParseError,
    OpenCodeError,
    OpenCodeLimitError,
    PolicyDenied,
    RunCancelled,
    ToolInputError,
)
from dotagent.core.first_word import PROVIDER_FIRST_TOKEN, mark_run
from dotagent.core.jsonutil import parse_json_object
from dotagent.core.logs import get_logger
from dotagent.core.paths import opencode_dir
from dotagent.core.text import redact_json, redact_known, truncate_middle
from dotagent.core.types import JsonObject
from dotagent.llm.call_markup import call_without_markup, without_call_markup
from dotagent.llm.opencode import OpenCodeProvider
from dotagent.llm.router import ModelRef, parse_model_ref
from dotagent.llm.traits import effective_effort
from dotagent.llm.types import ChatProvider, Message, ModelInfo, StreamDelta, ToolCall, assistant_message
from dotagent.llm.wire import get_obj, get_str
from dotagent.opencode.bridge import CallRunner, Door, ToolBridge, door_name, new_door, server_config, session_rules
from dotagent.opencode.events import (
    Compacted,
    Delivered,
    PartSeen,
    PermissionAsked,
    Piece,
    PieceKind,
    SessionBusy,
    SessionEvent,
    SessionFailed,
    SessionIdle,
    StepEnded,
    StepEvent,
    StepFailed,
    StepStarted,
    ToolSeen,
    read_event,
    session_of,
)
from dotagent.opencode.searches import SEARCH_GLOBS, search_reads
from dotagent.opencode.server import INSTRUCTION_PREFIX, OpenCodeServer, PromptFile
from dotagent.policy.paths import expand_path
from dotagent.policy.types import ActionInfo, Flag, Risk
from dotagent.runtime import Runtime
from dotagent.secrets import known_secrets
from dotagent.store.db import Store
from dotagent.store.endings import PREFIX_CUT_SHORT
from dotagent.store.models import RunRecord
from dotagent.tools.base import ToolResult
from dotagent.tools.channels import Channel
from dotagent.tools.context import ToolContext
from dotagent.tools.files import read_action, write_action
from dotagent.tools.groups import BROWSER_GROUP, group_of
from dotagent.tools.meta import FINISH_TOOL, FinishArgs
from dotagent.tools.registry import ToolRegistry, tools_for_mode
from dotagent.web.addresses import is_public_address

log = get_logger(__name__)

# The names of OpenCode's tools in Dot's timeline: ``opencode_shell``, ``opencode_edit``, ...
TOOL_PREFIX: str = "opencode_"
# OpenCode's own tools that write a file, each asking permission as "edit": ``write`` and ``edit`` for
# most models, ``patch`` (its input a ``patchText``, no path) for its GPT ones. What a chat wrote is
# read from these names under the prefix (item 4250).
EDIT_TOOLS: tuple[str, ...] = ("write", "edit", "patch")
_UNSAFE_NAME: re.Pattern[str] = re.compile(r"[^A-Za-z0-9_-]")
_EVENT_TEXT_CHARS: int = 4000
_RISK_RANK: dict[Risk, int] = {"safe": 0, "low": 1, "medium": 2, "high": 3}
_THINKING_CHARS: int = 12_000
_PREVIEW_CHARS: int = 200
# How long a new session's title may be.
_TITLE_CHARS: int = 80
# How a step of the agent ended, in OpenCode's words (the ``finish`` of its ``session.step.ended``): the agent goes on
# after a step that ended with a call of a tool, and stops after any other. A reply that stopped at the model's output
# limit is followed by another step in which OpenCode tells the agent to go on; a run whose last step ended so, or for a
# reason of the service's own, has only the half of an answer, as Dot's own loop counts it (item 552).
_GOES_ON: frozenset[str] = frozenset({"tool-calls", "unknown"})
_CUT_SHORT: frozenset[str] = frozenset({"length", "content-filter", "error"})
# The steps that end after the agent was told that the run's limit is reached before one that goes on ends the run:
# the step that was under way when the note arrived has not read it.
_LIMIT_GRACE_STEPS: int = 2
# How long after it was told of the time limit an agent whose step never ends (a session that hangs) is stopped and the
# run is over (item 1940): the step under way may be writing its answer, which a slow free model takes minutes over.
_LIMIT_GRACE_S: float = 300.0
# What the agent is told when the run's limit is reached: in a mode with finish (bridged since item 1695) to call it, as
# Dot's own loop's note asks, else to write its answer.
_LIMIT_NOTE: str = (
    "[system note] The limit of this run is reached: it has used {spent}. Stop now, in this reply: {ending} with what "
    "was reached (the numbers), what is missing and how to go on. Call no other tool: the run ends after this reply."
)
_LIMIT_FINISH: str = "call finish with success false and your final answer"
_LIMIT_REPLY: str = "write your final answer"
# What the agent is told when it asks for a subagent: the subagent's session would not be the run's, which Dot follows.
NO_SUBAGENT_NOTE: str = "Subagents are not available here: do this part of the work yourself, with your own tools."
# What the agent is told when it makes the same call a third time in a row: Dot's own runs get a nudge of the kind for a
# streak of one action.
_REPEATS: int = 3
DOOM_LOOP_NOTE: str = (
    "You made the same call with the same input three times in a row; it will not give anything new. Try another way,"
    " or say what stops you."
)
# What the agent is told when one of OpenCode's own tools besides the listed ones asks to act (its removal of a
# worktree).
NO_OPENCODE_NOTE: str = "OpenCode's worktrees are not available here: work in the folder you are in."
# What the agent is told when its webfetch names this Mac or its network, which Dot's own web tools do not reach either.
LOCAL_TARGET_NOTE: str = (
    "That address is on this Mac or its local network, which the web tools do not open ([web] allow_private_hosts)."
)
_WEB_TOOLS: frozenset[str] = frozenset({"webfetch", "websearch"})
_FENCE_NONCE_BYTES: int = 8
# Dot's tools the agent does not get although a run on Claude Code does (:func:`dotagent.agent.handover.door_tool`):
# those of what the agent's own tools do (read, write, edit, glob and grep for the files, webfetch and websearch for
# the web; item 284). Every other tool of Dot's is the agent's, as a run on Claude Code has it (item 1720): ``shell``,
# which OpenCode's own does not stand for (item 3824), Dot's look, a video, a draft, a wait, a skill saved, the team,
# the mail and calendars, the office and the rest, and since item 1695 finish and the plan's, which Dot's prompt tells
# it to use.
OPENCODE_OWN: frozenset[str] = frozenset(
    {
        "read_file",
        "write_file",
        "edit_file",
        "list_dir",
        "find_files",
        "search_files",
        "web_fetch",
        "web_search",
    }
)
# What the agent is told after Dot's own system prompt (item 1695): which of OpenCode's tools stand for Dot's that the
# prompt names, where Dot's other tools are, and that its finish ends the run.
_HARNESS: str = (
    "# This run's harness\n"
    "This run works as OpenCode's agent on one of Zen's free models. OpenCode's own tools do what the instructions "
    "above name Dot's file and web tools for: read, edit and write for read_file, edit_file and write_file, glob and "
    "grep for finding and searching files, webfetch and websearch for web_fetch and web_search. "
    "Dot's other tools are those of the MCP server {door} ({door}_<tool>): {tools}. Each call goes through Dot's "
    "rules and, where they say so, the owner's approval; a refused call says why, and you go on another way. "
    "Subagents are not available. {skills}{commands} {ending} Write every message in the language the owner writes "
    "in. Files you make go in Dot's workspace, {workspace}, unless the owner names another place."
)
_COMMANDS_WITH_SHELL: str = "What the instructions above name the shell tool for is done with {door}_shell."
# OpenCode has a ``skill`` tool of its own, which knows none of Dot's skills (item 4097).
_DOTS_SKILL: str = "Where the instructions above say to call the skill tool, call {door}_skill. "
_NO_COMMANDS: str = "This run has no shell: do not try to run commands."
_ENDS_WITH_FINISH: str = (
    "When the work is done, or cannot be done, call finish with your final answer, success true only if the goal was "
    "achieved and verified, questions for the decisions only the owner can make (asked on one card, never listed in "
    "the answer) and needs_from_user for anything else only the owner can give."
)
_ENDS_WITH_REPLY: str = "When the work is done, write your answer as your last reply: it is what the owner reads."


def harness_text(door: str, tools: Sequence[str], workspace: Path) -> str:
    """:data:`_HARNESS` for a run with the door's ``tools`` in ``workspace``."""
    ending: str = _ENDS_WITH_FINISH if FINISH_TOOL in tools else _ENDS_WITH_REPLY
    commands: str = _COMMANDS_WITH_SHELL.format(door=door) if "shell" in tools else _NO_COMMANDS
    skills: str = _DOTS_SKILL.format(door=door) if "skill" in tools else ""
    return _HARNESS.format(
        door=door, tools=", ".join(tools), skills=skills, commands=commands, workspace=workspace, ending=ending
    )


def instruction_entries(sections: Sequence[PromptSection], free_line: str, harness: str) -> dict[str, str]:
    """What OpenCode's agent is told after OpenCode's own prompt (item 1695), one instruction entry for each part that
    says something: the parts of the system prompt Dot's own loop builds (``sections``), the line of free mode, then
    the harness. Their keys keep that order, and a part of its own entry is told again only when it changed."""
    entries: dict[str, str] = {
        f"{INSTRUCTION_PREFIX}{index:02d}-{section.key}": section.text
        for index, section in enumerate(sections)
        if section.text
    }
    if free_line.strip():
        entries[f"{INSTRUCTION_PREFIX}98-free"] = free_line.strip()
    entries[f"{INSTRUCTION_PREFIX}99-harness"] = harness
    return entries


# What a run says when Zen's free tier turns a request down. Its own words say that the free tier serves OpenCode alone,
# but it says them to OpenCode's own command line as well, for a few minutes after many requests in a short time
# (measured 2026-10-15: refused from 17:48 to about 17:56, answered at 17:57, the same program and setup throughout).
FREE_TIER_REFUSED: str = (
    "Zen's free tier turned the request down for now (FreeTierError). It does so for a few minutes after many requests"
    " in a short time; try again in a few minutes, or pick another model"
)


# The type OpenCode gives the error of a free model whose free use is spent (seen 2026-12-24, HTTP 429).
_FREE_USE_SPENT: str = "provider.free-limit"


def _chat_path(thread_id: str) -> Path:
    return opencode_dir() / "chats" / f"{thread_id}.json"


def forget_chat(thread_id: str) -> None:
    """Let the chat's OpenCode session go: a rewind took out of the chat what the session saw (item 282), or a run
    failed in it (item 3752), so the chat's next run on OpenCode starts a new session, which reads the chat's history.
    Blocking."""
    _chat_path(thread_id).unlink(missing_ok=True)


def free_tier_refused(error: JsonObject) -> bool:
    """Whether an error of OpenCode's is Zen's free tier turning the request down: the answer it carries is a
    ``FreeTierError``."""
    body: str = get_str(get_obj(error, "response"), "body")
    if not body.startswith("{"):
        return False
    try:
        answer: JsonObject = parse_json_object(body, "zen error")
    except JsonParseError:
        return False
    return get_str(get_obj(answer, "error"), "type") == "FreeTierError"


def agent_failed(text: str, error: JsonObject) -> OpenCodeError:
    """The error that ends a run whose agent failed: Zen's free tier's refusal said as what it is, the end of its free
    use as an error of its own (item 4365), anything else in OpenCode's words."""
    if free_tier_refused(error):
        return OpenCodeError(FREE_TIER_REFUSED, {"error": error})
    if get_str(error, "type") == _FREE_USE_SPENT:
        return OpenCodeLimitError(f"OpenCode's agent failed: {text}", {"error": error})
    return OpenCodeError(f"OpenCode's agent failed: {text}", {"error": error})


def bridged(name: str, delegated: bool) -> bool:
    """Whether Dot's tool ``name`` is one the agent gets besides its own: one a run on Claude Code gets, for a run
    another run handed its work to (``delegated``) too, but for those of :data:`OPENCODE_OWN`."""
    return door_tool(name, delegated) and name not in OPENCODE_OWN


def bridged_tools(registry: ToolRegistry, run: RunRecord, agent_tools: frozenset[str] | None) -> ToolRegistry:
    """The tools of Dot's ``run`` gives the agent: the :func:`bridged` ones of its mode, and of those only the ones
    ``agent_tools`` names when the run is an agent's whose tools are bounded (item 86)."""
    delegated: bool = run.parent_run_id is not None
    return ToolRegistry(
        tools={
            tool.spec.name: tool
            for tool in tools_for_mode(registry, run.mode)
            if bridged(tool.spec.name, delegated) and (agent_tools is None or tool.spec.name in agent_tools)
        }
    )


def _resources(asked: PermissionAsked) -> str:
    return " ".join(asked.resources)


def _named(asked: PermissionAsked) -> tuple[str, ...]:
    """What the permission is about; one that names nothing cannot be weighed."""
    if not all(asked.resources or ("",)):
        raise ToolInputError(f"OpenCode asked for {asked.action} and named nothing", {"action": asked.action})
    return asked.resources


def _read_targets(asked: PermissionAsked, workspace: Path) -> tuple[Path, ...]:
    """The paths a read of OpenCode's is about: every file, or folder outside the session's, its permission names."""
    return tuple(expand_path(named.removesuffix("*") or ".", workspace) for named in _named(asked))


def _worst(actions: Sequence[ActionInfo], verb: str) -> ActionInfo:
    """The action of the file the policy weighs most, with the flags of all of them: a patch or a read of several files
    is as much as its worst file asks for."""
    ranked: list[ActionInfo] = sorted(actions, key=lambda action: (_RISK_RANK[action.risk], len(action.flags)))
    worst: ActionInfo = ranked[-1]
    flags: tuple[Flag, ...] = tuple(dict.fromkeys(flag for action in actions for flag in action.flags))
    if len(actions) == 1:
        return worst
    shown: str = truncate_middle(", ".join(action.target for action in actions), _PREVIEW_CHARS)
    # Every file in the target, one a line, so that a rule of the owner's and the main model read each of them, not
    # the worst alone (the code review of item 677).
    targets: str = "\n".join(action.target for action in actions)
    summary: str = f"{verb} {len(actions)} files: {shown}"
    return worst.model_copy(update={"flags": flags, "summary": summary, "target": targets})


def local_target(url: str) -> bool:
    """Whether ``url`` names this Mac or its network by itself: ``localhost`` or a name under it, or an address that is
    not public in any spelling a browser reads (the code review's Y1). A name that resolves to such an address is not
    seen here, as OpenCode looks names up itself."""
    host: str | None = browser_host(urlsplit(url).hostname or "")
    if host is None:
        return True
    bare: str = host.removesuffix(".")
    if host_matches(bare, ("localhost",)):
        return True
    try:
        return not is_public_address(bare)
    except ValueError:
        return False


def permission_action(
    asked: PermissionAsked,
    arguments: JsonObject,
    workspace: Path,
    protected: tuple[Path, ...],
    dot_paths: tuple[Path, ...],
) -> ActionInfo:
    """A permission OpenCode's agent asks for, as Dot's policy weighs the same action of one of its own tools:
    ``arguments`` is what the asking call was made with. An edit is weighed as a write of each file it writes, a read, a
    search or a folder outside the run's as a read of each, a fetch or a search of the web as reading the web, a load of
    one of OpenCode's own skills as a safe read. OpenCode's paths are relative to the session's folder, the run's
    ``workspace``. Raises :class:`ToolInputError` for one that does not say what it is about, and for one of a kind that
    is not in :data:`ASKED_ACTIONS`, which the agent is not given."""
    tool: str = f"{TOOL_PREFIX}{asked.action}"
    if not arguments:
        raise ToolInputError(f"OpenCode's call for {asked.action} could not be read", {"action": asked.action})
    match asked.action:
        case "edit":
            edit: ActionInfo = _worst(
                [
                    write_action(tool, expand_path(path, workspace), workspace, protected, dot_paths, "Write")
                    for path in _named(asked)
                ],
                "Write",
            )
            # OpenCode's agent writes outside Dot's file tools and their undo journal: a change of Dot's own files,
            # which those tools make once the user agrees (item 398), stays refused to it outside yolo (item 433).
            return edit.model_copy(update={"flags": ("secret_access",)}) if "self_change" in edit.flags else edit
        case "glob" | "grep":
            # The folder is the call's ``path``, else the session's: what the permission names is the pattern.
            folder: Path = expand_path(get_str(arguments, "path") or ".", workspace)
            glob: str = get_str(arguments, SEARCH_GLOBS[asked.action])
            greps: bool = asked.action == "grep"
            return _worst(search_reads(tool, folder, glob, greps, workspace, protected, dot_paths), "Read")
        case "read" | "external_directory":
            return _worst(
                [
                    read_action(tool, target, workspace, protected, dot_paths, "Read")
                    for target in _read_targets(asked, workspace)
                ],
                "Read",
            )
        case "webfetch":
            url: str = get_str(arguments, "url") or _resources(asked)
            return ActionInfo(
                tool=tool, kind="network", risk="low", summary=f"Fetch {url}", target=url, flags=url_flags(url)
            )
        case "websearch":
            query: str = get_str(arguments, "query") or _resources(asked)
            return ActionInfo(
                tool=tool, kind="network", risk="low", summary=f"Search the web for {query}", target=query, flags=()
            )
        case "skill":
            skill: str = " ".join(_named(asked))
            return ActionInfo(
                tool=tool, kind="read", risk="safe", summary=f"Load OpenCode's skill {skill}", target=skill, flags=()
            )
        case _:
            raise ToolInputError(
                f"Dot does not give OpenCode's agent {asked.action}: go on without it", {"action": asked.action}
            )


def turned_down(action: str, tool: str, arguments: JsonObject, repeats: int) -> str | None:
    """Why a permission of OpenCode's is refused before anything weighs it, else ``None``: a subagent, a tool of
    OpenCode's Dot does not offer, and a call made the same way :data:`_REPEATS` times in a row."""
    if action == "subagent":
        return NO_SUBAGENT_NOTE
    if tool.startswith("opencode_"):
        return NO_OPENCODE_NOTE
    return DOOM_LOOP_NOTE if repeats >= _REPEATS else None


def _channel(tool: str) -> Channel:
    if tool == "shell":
        return "command"
    return "web" if tool in _WEB_TOOLS else "agent"


@dataclass
class _Call:
    """A tool call of the agent as the run follows it: its policy action once it asked, the time it waited there, and
    what decided it when the gate let it through (item 474)."""

    announced: bool = False
    ended: bool = False
    # The tool and what the agent called it with, once OpenCode showed them (the folder a command runs in, item 677),
    # when it started, and how many calls in a row, this one included, were made the same way.
    tool: str = ""
    arguments: JsonObject = field(default_factory=dict)
    started_ms: int | None = None
    repeats: int = 1
    action: ActionInfo | None = None
    waited_s: float = 0.0
    decision: StepDecision | None = None
    patch_targets: dict[str, str] = field(default_factory=dict)
    # The call as the chat keeps it, for a tool of OpenCode's own (item 4061).
    stored: ToolCall | None = None

    def asked(self, action: ActionInfo, resources: tuple[str, ...], directory: Path) -> None:
        """The agent asks to act for this call. OpenCode may ask twice for one call (a folder outside the workspace,
        then the edit itself): the call's action and decision are those of its last ask, the decision only once the
        gate lets it through."""
        self.action = action
        self.decision = None
        self.patch_targets.clear()
        targets = action.target.splitlines()
        if action.kind == "write" and len(targets) == len(resources) == len(set(targets)):
            # Keep the permission's pre-action names; no resolving paths again after a move or deletion.
            for resource, target in zip(resources, targets, strict=True):
                for name in (resource, normpath(str(directory / resource)), target):
                    if self.patch_targets.setdefault(name, target) != target:
                        self.patch_targets.clear()
                        return


def _remaining_patch(event: ToolSeen, call: _Call) -> tuple[str, ...] | None:
    """The permission targets minus what the ordered completion proves is gone; None for unestablished changes."""
    if (
        call.action is None
        or call.action.kind != "write"
        or call.decision is None
        or not call.patch_targets
        or not event.patch_paths
    ):
        return None
    removed: set[str] = set()
    for source, resource, status in event.patch_paths:
        old, new = call.patch_targets.get(normpath(source)), call.patch_targets.get(resource)
        if old is None or new is None:
            return None
        if status != "modified" and old != new:
            return None
        if status == "deleted" or old != new:
            removed.add(old)
        if status != "deleted":
            removed.discard(new)
    return tuple(path for path in call.action.target.splitlines() if path not in removed)


def step_result(
    event: ToolSeen, name: str, call: _Call, text: str, seconds: float, tainted: bool, known: Sequence[str]
) -> JsonObject:
    """The ``tool_result`` event of one of OpenCode's calls, as the executor writes one of Dot's own: a call that asked
    the gate keeps its action, its flags and what decided it (item 474: ``None`` for one the gate did not let through);
    one that never asked has no summary and no action. The secrets Dot holds (``known``) are
    masked in what it says of the call, as they are in the executor's (item 551)."""
    action: ActionInfo | None = None if call.action is None else masked_action(call.action, known)
    written: JsonObject = {}
    if name == "opencode_patch" and event.status == "completed":
        paths = _remaining_patch(event, call)
        if paths is not None:
            written["written_target"] = "\n".join(redact_known(path, known) for path in paths)
    return {
        **written,
        "call_id": event.call_id,
        "tool": name,
        "ok": event.status == "completed",
        "text": truncate_middle(redact_known(text, known), _EVENT_TEXT_CHARS),
        "images": [],
        "seconds": round(seconds, 2),
        "waited_s": round(call.waited_s, 2),
        "summary": action.summary if action is not None else "",
        "kind": action.kind if action is not None else "",
        "risk": action.risk if action is not None else "",
        "target": action.target if action is not None else "",
        "site": "",
        # How many steps of a batched call it carried, as the executor counts them: OpenCode's tools batch none.
        "steps": 0,
        "channel": _channel(event.tool),
        "tainted": tainted,
        "decision": None if call.decision is None else call.decision.model_dump(mode="json"),
        "flags": [] if action is None else list(action.flags),
    }


@dataclass
class _Step:
    """A step of the agent (one assistant message of OpenCode's): its parts' text and thinking, and its tool calls."""

    started: float
    parts: dict[str, PieceKind] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)
    tools: list[str] = field(default_factory=list)
    # How many of the owner's messages had been sent to the session when the step began (item 4104).
    owner_messages: int = 0

    def text(self, kind: PieceKind) -> str:
        return "".join(text for part, text in self.texts.items() if self.parts.get(part) == kind)


@dataclass(frozen=True)
class _Ended:
    """OpenCode's event stream ended: its server stopped."""


@dataclass(frozen=True)
class _Stopped:
    """The run was stopped."""


@dataclass(frozen=True)
class _Broke:
    error: BaseException


@dataclass(frozen=True)
class _Answered:
    """A permission the agent asked for was answered."""


type _Item = JsonObject | UserInput | _Ended | _Stopped | _Broke | _Answered


@dataclass
class _Follow:
    """One run's following of OpenCode's session: what it has seen so far, and what it answers."""

    agent: AgentRun
    server: OpenCodeServer
    session_id: str
    directory: Path
    vision: bool
    queue: asyncio.Queue[_Item]
    # What the names of Dot's own tools start with in the session (``dot_1a2b3c4d_``): their calls show as Dot's.
    door: str
    # How long the session may say nothing while no tool works for it and no permission waits on the owner
    # (``[providers.opencode] silence_s``, item 1940).
    silence_s: float
    # The run's calls as the chat keeps them (item 4061).
    chat: ChatCalls
    # When the run began (monotonic seconds) and its limits (``[agent] run_max_minutes`` and ``run_max_tokens``, which
    # the loop of Dot's own runs reads between its steps too, item 552), the limit the agent was told of and how many
    # steps ended since, and the limit once the agent went on regardless: the run ends failed then.
    started: float = field(default_factory=time.monotonic)
    limits: RunLimits | None = None
    told: LimitReached | None = None
    told_at: float | None = None
    since_told: int = 0
    over: LimitReached | None = None
    # Whether the agent has Dot's finish (a mode that ends with one).
    finishes: bool = False
    # The agent's finishes since its last other call (item 1695): the run ends as the newest says.
    finished_calls: list[FinishArgs] = field(default_factory=list)
    # The owner's messages sent to the session while the run is open (item 4104).
    owner_messages: int = 0
    # The step (its message) that called Dot's finish last: a call of OpenCode's own in that same step ran beside it,
    # not after it, and drops nothing.
    finish_step: str | None = None
    # What the agent's finish said (item 1695), ``None`` until it calls it, and again after a later call of Dot's tools.
    finished: FinishArgs | None = None
    # The finish that a message of the owner's dropped, until one stands again (item 4104), and how many times the agent
    # was sent back to finish the whole.
    dropped: DroppedFinish | None = None
    nudges: int = 0
    # How the run fails when that message got nothing but empty replies.
    unanswered: RunOutcome | None = None
    # The text of the newest step, empty when it wrote none: which nudge an uncalled finish gets.
    last_text: str = ""
    # How the newest step ended, in OpenCode's words.
    finish: str = ""
    steps: int = 0
    # The prompts the run sent, the ids OpenCode gave them and the ids of those the session took into its work.
    prompts: int = 0
    sent: set[str] = field(default_factory=set)
    delivered: set[str] = field(default_factory=set)
    assistants: dict[str, _Step] = field(default_factory=dict)
    open_steps: set[str] = field(default_factory=set)
    started_parts: set[tuple[str, str]] = field(default_factory=set)
    ended_parts: set[tuple[str, str]] = field(default_factory=set)
    # The tool and input of the last call, and how many calls in a row were made so.
    last_call: tuple[str, str] = ("", "")
    streak: int = 0
    calls: dict[tuple[str, str], _Call] = field(default_factory=dict)
    answer: str = ""
    added: int = 0
    # ``added`` and the calls' rows as a message of the owner's was stored that OpenCode has not accepted yet: a Stop
    # leaves the session short of it, however many calls were kept meanwhile (item 4061). ``None`` with none.
    unaccepted: int | None = None
    unread_inputs: int = 0
    # The message :meth:`steer` took and the chat does not hold yet: the run's end gives it back (item 3849).
    unstored: UserInput | None = None
    asks: set[asyncio.Task[None]] = field(default_factory=set)
    # The permissions the agent asked for, by id: each is decided once.
    asked: set[str] = field(default_factory=set)
    # Set as the run ends: nothing is allowed from then on.
    closing: bool = False
    idle: bool = False
    # When the run last heard from the session or the owner (monotonic seconds), and the calls of tools at work, which
    # a long command keeps silent (item 1940).
    heard: float = field(default_factory=time.monotonic)
    running: set[tuple[str, str]] = field(default_factory=set)
    pending: set[tuple[str, str]] = field(default_factory=set)
    # What the agent writes and thinks, as it comes, masked as the step's stored message is (item 551).
    stream: StreamMask = field(init=False)

    def __post_init__(self) -> None:
        self.stream = StreamMask(self.show, STREAM_WINDOW_S)

    @property
    def runtime(self) -> Runtime:
        return self.agent.runtime

    async def show(self, delta: StreamDelta) -> None:
        mark_run(self.agent.run.id, PROVIDER_FIRST_TOKEN)
        await self.emit("delta", delta_event(delta, self.steps + 1, said_in_harness(self.agent.run.mode)), False)

    async def pump_inbox(self) -> None:
        """A message moved to the event queue still belongs to this run when an earlier idle report arrives."""
        while True:
            try:
                sent = await self.agent.inbox.get()
            except asyncio.QueueShutDown:
                return
            self.unread_inputs += 1
            self.queue.put_nowait(sent)

    async def end_pumps(self, pumps: Sequence[asyncio.Task[None]]) -> None:
        """Cancel ``pumps``, and put the messages moved to the event queue that no step took back into the inbox, where
        the run's end keeps them."""
        for task in pumps:
            task.cancel()
        await asyncio.gather(*pumps, return_exceptions=True)
        return_unread(self.unstored, self.queue, self.agent.inbox)

    async def prompt(self, text: str, files: tuple[PromptFile, ...]) -> None:
        self.idle = False
        self.finish = ""
        self.prompts += 1
        self.sent.add(await self.server.prompt(self.session_id, text, files))

    async def emit(self, kind: str, data: JsonObject, persisted: bool) -> None:
        await self.runtime.bus.emit(self.agent.run.id, kind, data, persisted)

    def step_of(self, message_id: str) -> _Step | None:
        return self.assistants.get(message_id)

    def settled(self) -> bool:
        """Whether the session took every prompt the run sent and no permission it asked for is still being answered:
        an idle session then has nothing left to do, while a prompt it has not taken yet starts it again."""
        return (
            self.idle
            and len(self.sent & self.delivered) >= self.prompts
            and not self.working()
            and not self.open_steps
            and not self.pending
            and not self.unread_inputs
            and self.agent.inbox.empty()
        )

    def _drop_finish(self) -> None:
        """A message of the owner's drops the finish that stands, if one does (item 4104): it is kept as
        :attr:`dropped`, so that the agent is sent back to finish the whole."""
        if self.finished_calls:
            self.dropped = dropped_by_message(self.finished_calls[-1], self.dropped)
            self.finished_calls.clear()

    def end_text(self, answer: str) -> str:
        """What the run ends with and the chat keeps as its closing message (item 4104): the answer of the finish that
        stands, else a dropped one's with the replies since, else ``answer``, the agent's last."""
        if self.finished_calls:
            return self.finished_calls[-1].answer
        return answer if self.dropped is None else dropped_outcome(self.dropped, None).result

    async def _settled_or_nudge(self) -> bool:
        """Whether the run ends now that the session settled: an agent whose finish a message of the owner's dropped,
        and that ended its turn without a new one, is sent back to finish the whole, as on the plan's run
        (:func:`uncalled_finish`, item 4104); once its nudges are spent the run ends as the dropped finish said
        (:func:`_outcome`)."""
        if not self.settled():
            return False
        if self.dropped is None or self.finished_calls or self.finish in _CUT_SHORT:
            return True
        decision: RunOutcome | SendBack | None = uncalled_finish(
            None, True, self.nudges, self.runtime.config.agent.finish_nudges, self.last_text
        )
        if isinstance(decision, SendBack):
            self.nudges += 1
            await self.prompt(decision.note, ())
            return False
        self.unanswered = decision
        return True

    async def follow(self) -> str:
        """Read the session's events until the agent has nothing left to do; the agent's last answer."""
        try:
            return await self._follow()
        finally:
            # A step that failed leaves no words heard for a timer to show after it (item 2198).
            self.stream.drop()

    async def _follow(self) -> str:
        while True:
            item: _Item | None = await self.next_item()
            if item is None:
                if await self.quiet():
                    return self.answer
                continue
            match item:
                case _Stopped():
                    raise RunCancelled("the run was stopped", {"run_id": self.agent.run.id})
                case _Ended():
                    raise OpenCodeError("OpenCode's server stopped during the run", {"session": self.session_id})
                case _Broke(error=error):
                    raise error
                case UserInput():
                    self.unread_inputs -= 1
                    await self.steer(item)
                case _Answered():
                    if await self._settled_or_nudge():
                        return self.answer
                case _:
                    event: SessionEvent | None = read_event(item, self.session_id)
                    if event is not None and await self.seen(event):
                        return self.answer

    def working(self) -> bool:
        """Whether a tool works for the agent or a permission it asked for waits on the owner: no silence then."""
        return bool(self.running) or bool(self.asks)

    def deadline(self) -> float | None:
        """When the run's time limit is spent (monotonic seconds), ``None`` without one."""
        if self.limits is None or self.limits.max_minutes <= 0:
            return None
        return self.started + self.limits.max_minutes * 60.0

    def wake_in(self, now: float) -> float | None:
        """How long the run may wait for the next item before it looks at the clock (item 1940): until the silence is
        spent (not while :meth:`working`), and until the time limit is spent, or, once the agent was told of it, until
        :data:`_LIMIT_GRACE_S` after; ``None``: as long as it takes."""
        waits: list[float] = []
        if not self.working():
            waits.append(self.heard + self.silence_s - now)
        deadline: float | None = self.deadline()
        if deadline is not None:
            waits.append((deadline if self.told_at is None else max(deadline, self.told_at + _LIMIT_GRACE_S)) - now)
        return max(0.0, min(waits)) if waits else None

    async def next_item(self) -> _Item | None:
        """The next item of the run's queue, or ``None`` when :meth:`wake_in` passed without one. OpenCode's stream
        carries every session's events: only the run's own session breaks its silence."""
        try:
            async with asyncio.timeout(self.wake_in(time.monotonic())):
                item: _Item = await self.queue.get()
        except TimeoutError:
            return None
        if not isinstance(item, dict) or session_of(item) == self.session_id:
            self.heard = time.monotonic()
        return item

    async def quiet(self) -> bool:
        """What the clock says when no item came (item 1940): past the time limit, the agent is told of it once, and
        a run whose agent still has not ended :data:`_LIMIT_GRACE_S` later is over (True); a session silent for
        ``silence_s`` while no tool works for it fails the run with :class:`OpenCodeError`."""
        now: float = time.monotonic()
        deadline: float | None = self.deadline()
        if self.limits is not None and deadline is not None and now >= deadline:
            if self.told is None:
                tokens: int = await self.runtime.store.family_tokens(self.agent.run.id)
                reached: LimitReached | None = limit_reached(self.limits, now - self.started, tokens)
                if reached is not None:
                    await self.tell_limit(reached)
                return False
            if self.told_at is not None and now >= self.told_at + _LIMIT_GRACE_S:
                log.warning("opencode_limit_over", run_id=self.agent.run.id, spent=limit_spent(self.told))
                self.over = self.told
                return True
        silent: float = now - self.heard
        if not self.working() and silent >= self.silence_s:
            log.warning("opencode_silent", run_id=self.agent.run.id, session=self.session_id, silence_s=silent)
            raise OpenCodeError(
                f"OpenCode's agent said nothing for {round(silent)} s while no tool worked for it, so Dot ended it",
                {"run_id": self.agent.run.id, "session": self.session_id, "silence_s": round(silent, 1)},
            )
        return False

    async def seen(self, event: SessionEvent) -> bool:
        """Show ``event``; whether the agent has nothing left to do after it."""
        match event:
            case Delivered():
                self.delivered.add(event.inbox_id)
            case Compacted():
                await self.runtime.store.add_run_tokens(self.agent.run.id, event.input_tokens, event.output_tokens)
            case PermissionAsked():
                self.ask(event)
            case SessionFailed():
                raise agent_failed(event.message, event.detail)
            case SessionBusy():
                self.idle = False
            case SessionIdle():
                self.idle = True
                return await self._settled_or_nudge()
            case _:
                return await self._step_event(event)
        return False

    async def _step_event(self, event: StepEvent) -> bool:
        match event:
            case StepStarted():
                await self._step_started(event)
            case PartSeen():
                await self.part(event)
            case Piece():
                await self.piece(event)
            case ToolSeen():
                await self.tool(event)
            case StepEnded():
                return await self.step_ended(event)
            case StepFailed():
                self.open_steps.discard(event.message_id)
        return False

    async def _step_started(self, event: StepStarted) -> None:
        key = (event.message_id, event.part_id)
        if key in self.started_parts:
            return
        self.started_parts.add(key)
        self.idle = False
        self.open_steps.add(event.message_id)
        self.stream.begin(await asyncio.to_thread(known_secrets, filled=True))
        self.assistants.setdefault(
            event.message_id, _Step(started=time.monotonic(), owner_messages=self.owner_messages)
        )

    async def part(self, event: PartSeen) -> None:
        step: _Step | None = self.step_of(event.message_id)
        if step is None:
            return
        step.parts[event.part_id] = event.kind
        if event.text:
            step.texts[event.part_id] = event.text

    async def piece(self, event: Piece) -> None:
        step: _Step | None = self.step_of(event.message_id)
        kind: PieceKind | None = None if step is None else step.parts.get(event.part_id)
        if step is None or kind is None:
            return
        step.texts[event.part_id] = step.texts.get(event.part_id, "") + event.text
        await self.stream(StreamDelta(kind=kind, text=event.text))

    def _take_tool(self, call: _Call, event: ToolSeen) -> bool:
        key = (event.message_id, event.call_id)
        if call.ended:
            return False
        call.tool = event.tool or call.tool
        call.arguments = event.input or call.arguments
        if event.status == "pending":
            if not call.announced:
                self.pending.add(key)
            return False
        self.pending.discard(key)
        if event.status == "running":
            self.running.add(key)
            call.started_ms = event.started_ms
            made: tuple[str, str] = (call.tool, json.dumps(call.arguments, sort_keys=True))
            self.streak = self.streak + 1 if made == self.last_call else 1
            self.last_call = made
            call.repeats = self.streak
        else:
            call.ended = True
            self.running.discard(key)
        if not call.announced and call.tool != f"{self.door}{FINISH_TOOL}":
            self.dropped = after_work(self.dropped)
        return True

    async def tool(self, event: ToolSeen) -> None:
        step: _Step | None = self.step_of(event.message_id)
        if step is None:
            return
        # The words before a call are shown before what the call does (item 2198).
        await self.stream.show_heard()
        call: _Call = self.calls.setdefault((event.message_id, event.call_id), _Call())
        if not self._take_tool(call, event):
            return
        event = event.model_copy(update={"tool": call.tool, "input": call.arguments})
        if event.tool.startswith(self.door):
            # A tool of Dot's: the call runs as Dot's loop runs one, which shows it in the timeline under its own name.
            if not call.announced:
                call.announced = True
                # A step that acts starts the count of replies told to finish again, as on the plan's run.
                self.nudges = 0
                step.tools.append(event.tool.removeprefix(self.door))
                if event.tool.removeprefix(self.door) == FINISH_TOOL:
                    self.finish_step = event.message_id
            return
        name: str = f"{TOOL_PREFIX}{event.tool}"
        # The secrets Dot holds are masked word for word, as the executor masks those of its own calls (item 525).
        known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
        if not call.announced:
            # A call of OpenCode's own tool after a finish is work, which drops what the finish said, as any call does
            # on the Claude plan (item 1695's pre-push review); one of the finish's own step ran beside it and is not.
            if event.message_id != self.finish_step:
                self.finished_calls.clear()
            call.announced = True
            self.nudges = 0
            step.tools.append(name)
            await self.emit(
                "tool_call", {"call_id": event.call_id, "tool": name, "args": redact_json(event.input, known)}, True
            )
            call.stored = _own_call(name, event.input)
            await self.chat.begins(call.stored)
            # Told as the Dot tool that does the same (item 1976): its line then reads as one of Dot's.
            same: SameCall | None = opencode_call(event.tool, event.input)
            if same is not None:
                await tell_call(
                    self.runtime.bus, self.runtime.store, self.agent.run.id, event.call_id, same.tool, same.args, known
                )
        if event.status == "running":
            return
        ok: bool = event.status == "completed"
        if ok and call.action is not None:
            self.agent.gate.observe(call.action)
            self.runtime.peers.saw(self.agent.run.id, name, call.action)
        seconds: float = (
            (event.ended_ms - call.started_ms) / 1000
            if event.ended_ms is not None and call.started_ms is not None
            else 0.0
        )
        said: str = event.output if ok else event.error
        # Masked as the timeline's is: its own output never passed Dot's executor.
        await self._keep_own_result(call, redact_known(said, known))
        result: JsonObject = step_result(event, name, call, said, seconds, self.agent.gate.tainted, known)
        await self.emit("tool_result", result, True)

    async def _keep_own_result(self, call: _Call, said: str) -> None:
        """Keep what a call of OpenCode's own tool brought in the chat; a page's words in the fence Dot's own web tools
        give them, which tells the next model that they are data."""
        if call.stored is None:
            return
        if call.tool in _WEB_TOOLS:
            said = fence_untrusted(
                get_str(call.arguments, "url") or call.tool, said, secrets.token_hex(_FENCE_NONCE_BYTES)
            )
        await self.chat.ended(call.stored, said, ())

    async def step_ended(self, event: StepEnded) -> bool:
        # The same end told twice must not publish the step or charge its tokens twice.
        key = (event.message_id, event.part_id)
        if key in self.ended_parts:
            return False
        self.ended_parts.add(key)
        self.open_steps.discard(event.message_id)
        step: _Step | None = self.step_of(event.message_id)
        if step is None:
            return False
        # A finish called in a step the owner's message arrived during was called before that step read it, so it does
        # not stand over the reply to the message (item 4104); by the step's end its call has been noted. One that
        # stands is the whole the agent was sent back for.
        if event.message_id == self.finish_step and step.owner_messages != self.owner_messages:
            self._drop_finish()
        elif event.message_id == self.finish_step and self.finished_calls:
            self.dropped = None
            self.nudges = 0
        # What the stream still holds of the step (the word being written, item 551) goes out under the step's own
        # number: let go after the step was counted, it came under the next one, and the page drew it as a message of
        # its own and left the step's message streaming, the answer under both (item 660).
        await self.stream.flush()
        self.steps += 1
        self.finish = event.reason
        run_id: str = self.agent.run.id
        await self.runtime.store.add_run_tokens(run_id, event.input_tokens, event.output_tokens)
        await self.runtime.store.set_run_steps(run_id, self.steps)
        thinking: str = step.text("thinking")
        written: str = step.text("text")
        # OpenCode's replies do not pass Dot's router: a call written into the words is cut here (item 4042).
        text: str = without_call_markup(written)
        if text != written:
            log.warning("model_call_markup_cut", model=self.agent.run.model, run_id=run_id)
        self.last_text = text.strip()
        if text.strip():
            self.answer = text.strip()
            # A plain reply after a dropped finish is kept with it (item 4104); words beside a call say what comes next.
            if self.dropped is not None and not step.tools:
                self.dropped = with_reply(self.dropped, self.last_text)
        known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
        await self.emit(
            "assistant",
            {
                "step": self.steps,
                "text": redact_known(text, known),
                "thinking": truncate_middle(redact_known(thinking, known), _THINKING_CHARS),
                "thinking_chars": len(thinking),
                "tool_calls": list(step.tools),
                "input_tokens": event.input_tokens,
                "output_tokens": event.output_tokens,
                "cached_tokens": event.cached_tokens,
                "seconds": round(time.monotonic() - step.started, 3),
                "finish": event.reason,
            },
            True,
        )
        if event.reason in _GOES_ON:
            self.idle = False
            await self.keep_to_limits()
            return self.over is not None
        return await self._settled_or_nudge()

    async def keep_to_limits(self) -> None:
        """Read the run's limits after a step that the agent goes on from, as the loop reads them between its steps
        (item 552): the first step that ends past one tells the agent to stop and answer, and a run whose agent still
        goes on after :data:`_LIMIT_GRACE_STEPS` more steps is over (``over``): it ends failed and the agent is
        stopped."""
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
        await self.tell_limit(reached)

    async def tell_limit(self, reached: LimitReached) -> None:
        """Tell the agent once that the run's limit is reached: stop now and answer."""
        self.told = reached
        self.told_at = time.monotonic()
        log.info("opencode_limit_reached", run_id=self.agent.run.id, spent=limit_spent(reached))
        await self.emit(LIMIT_EVENT, limit_event_data(reached), True)
        ending: str = _LIMIT_FINISH if self.finishes else _LIMIT_REPLY
        await self.prompt(_LIMIT_NOTE.format(spent=limit_spent(reached), ending=ending), ())

    def ask(self, event: PermissionAsked) -> None:
        """Decide the permission in a task of its own: the owner may take a while, and the run reads on meanwhile. One
        told again is not decided again: the owner would be asked twice, and the second answer, to a question that is
        gone, would fail the run."""
        if event.request_id in self.asked:
            return
        self.asked.add(event.request_id)
        task: asyncio.Task[None] = asyncio.create_task(
            self.decide(event), name=f"opencode-permission-{event.request_id}"
        )
        self.asks.add(task)
        task.add_done_callback(self.decided)

    def decided(self, task: asyncio.Task[None]) -> None:
        """A permission was answered; one whose answer failed fails the run, where it reads its events."""
        error: BaseException | None = None if task.cancelled() else task.exception()
        if error is not None:
            # Keep the error outstanding until the event loop raises it; an earlier idle must not hide it.
            self.queue.put_nowait(_Broke(error=error))
            return
        self.asks.discard(task)
        if not task.cancelled():
            # The session may have gone idle while the answer was on its way: the run looks again then.
            self.queue.put_nowait(_Answered())

    def _asking_call(self, event: PermissionAsked) -> _Call:
        ref = event.call_id or event.request_id
        key = (event.message_id, ref)
        if not event.message_id:
            # Older senders can omit the message; do not attach one message's arguments to another.
            live = [k for k, call in self.calls.items() if k[1] == ref and not call.ended]
            if len(live) == 1:
                key = live[0]
        return self.calls.setdefault(key, _Call())

    async def refuse(self, request_id: str, message: str) -> None:
        await self.server.refuse(self.session_id, request_id, message)

    async def decide(self, event: PermissionAsked) -> None:
        runtime: Runtime = self.runtime
        call: _Call = self._asking_call(event)
        refusal: str | None = turned_down(event.action, call.tool, call.arguments, call.repeats)
        if refusal is not None:
            await self.refuse(event.request_id, refusal)
            return
        try:
            action: ActionInfo = permission_action(
                event, call.arguments, self.directory, runtime.protected, runtime.dot_paths
            )
        except ToolInputError as refused:
            # A step that cannot be told (a path or a line with a NUL character, item 727) is refused, the run goes on.
            await self.refuse(event.request_id, refused.message)
            return
        call.asked(action, event.resources, self.directory)
        # An edit that would step on another run at work is refused, as a call of Dot's own tools is (item 301).
        held: str | None = runtime.peers.conflict(self.agent.run.id, action.tool, action)
        if held is not None:
            await self.refuse(event.request_id, held)
            return
        if event.action == "webfetch":
            verdict: UrlVerdict = check_url(
                action.target, runtime.config.browser.allowed_hosts, runtime.config.browser.blocked_hosts
            )
            if not verdict.allowed:
                await self.refuse(event.request_id, verdict.reason)
                return
            if not runtime.config.web.allow_private_hosts and local_target(action.target):
                await self.refuse(event.request_id, LOCAL_TARGET_NOTE)
                return
        asked_at: float = time.monotonic()
        try:
            # What OpenCode asks for, whole: an action's target may show it cut (item 525).
            asked: JsonObject = {
                "patterns": list(event.resources),
                "metadata": event.metadata,
                "input": call.arguments,
            }
            authorized: Authorization = await self.agent.gate.authorize_recorded(action, asked)
            call.decision = authorized.decision
            note: str = authorized.note
            await self.agent.gate.wait_free()
        except (ApprovalRejected, PolicyDenied) as refused:
            await self.refuse(event.request_id, refused.message)
            return
        except HandedOff as handed:
            await self.refuse(event.request_id, f"The owner did this step themselves: {handed.message}")
            return
        finally:
            call.waited_s += time.monotonic() - asked_at
        await self.let_run(event.request_id, action, note)

    async def let_run(self, request_id: str, action: ActionInfo, note: str) -> None:
        """Allow the step the gate let through, and pass on what the owner wrote with it; nothing once the run is
        stopping, as its interrupt ends the question and an allow that came first would run the step (item 3824)."""
        if self.closing or self.agent.cancel.is_set():
            return
        await self.server.allow(self.session_id, request_id)
        # A stop may have come meanwhile, and a prompt after it would start the agent again, outside any run.
        if note and not (self.closing or self.agent.cancel.is_set()):
            await self.prompt(f"[The owner approved {action.summary} and wrote: “{note}”]", ())

    async def steer(self, sent: UserInput) -> None:
        """The owner's message while the agent works: kept in the chat and handed to the agent, which reads it once
        its step ends."""
        # What comes after a finish goes on with the work: the run ends as the agent's next finish says, not as the one
        # before the message did (item 4104, as on the plan's run).
        if sent.reopens_work():
            self.owner_messages += 1
            self._drop_finish()
            self.nudges = 0
        self.unstored = sent
        runtime: Runtime = self.runtime
        run_id: str = self.agent.run.id
        note: Message = await message_with_attachments(
            runtime, self.agent.run.thread_id, run_id, sent.text, sent.files, self.vision
        )
        # As Dot's own loop takes it (item 902): one place for what a message does to the run's trust.
        self.agent.gate.take(sent)
        self.unaccepted = self.since_opening
        # To its end though the run is stopped meanwhile: a write under way commits though its waiter is cancelled.
        await uncancelled(self._keep_steer(sent, note))
        await self.prompt(note.content, _prompt_files(sent.files, self.vision))
        # Counted once OpenCode accepted it: a stop meanwhile leaves it to the chat's next run to send (item 2434).
        self.added += 1
        self.unaccepted = None

    @property
    def since_opening(self) -> int:
        """The messages the chat holds after the run's goal and notes that the session has too."""
        return self.added + self.chat.rows

    @property
    def heard_after_opening(self) -> int:
        """:attr:`since_opening`, short of a message of the owner's that OpenCode has not accepted."""
        return self.since_opening if self.unaccepted is None else self.unaccepted

    async def _keep_steer(self, sent: UserInput, note: Message) -> None:
        """Store ``note``, the message ``sent`` made, in the chat and tell the pages of it."""
        if sent.pending_steer is None:
            await self.runtime.store.append_messages(self.agent.run.thread_id, [note])
        else:
            await self.runtime.store.append_messages(self.agent.run.thread_id, [note], pending_steer=sent.pending_steer)
        self.unstored = None
        await self.emit("steer", steer_event(sent, self.agent.gate.tainted), True)


def _own_call(name: str, arguments: JsonObject) -> ToolCall:
    """A call of OpenCode's own tool as the chat keeps it (item 4061): with an id of Dot's, as OpenCode's are its
    model's own and may repeat, and the name in the letters every provider takes."""
    return ToolCall(id=f"oc-{secrets.token_hex(6)}", name=_UNSAFE_NAME.sub("_", name)[:64], arguments=arguments)


def _prompt_files(files: tuple[StoredAttachment, ...], vision: bool) -> tuple[PromptFile, ...]:
    """The pictures that go to the agent as files, for a model that can see; their text, and the description of the
    pictures for a model that cannot, is in the message's text already."""
    if not vision:
        return ()
    return tuple(PromptFile(path=Path(file.path), name=file.name) for file in files if file.kind == "image")


async def _pump_events(stream: AsyncIterator[JsonObject], queue: asyncio.Queue[_Item]) -> None:
    try:
        async for event in stream:
            queue.put_nowait(event)
    except OpenCodeError as error:
        queue.put_nowait(_Broke(error=error))
        return
    queue.put_nowait(_Ended())


async def _pump_stop(cancel: asyncio.Event, queue: asyncio.Queue[_Item]) -> None:
    await cancel.wait()
    queue.put_nowait(_Stopped())


async def _stop_agent(server: OpenCodeServer, session_id: str) -> None:
    """Stop the agent of a run that ends before it did; the run's own error is what is raised."""
    try:
        await server.interrupt(session_id)
    except OpenCodeError as error:
        log.warning("opencode_abort_failed", session=session_id, error=error.message, context=error.context)


async def _session(
    server: OpenCodeServer, thread_id: str, directory: Path, title: str, earlier: list[Message]
) -> ChatSession:
    """The OpenCode session of the chat: the one kept for it while OpenCode still has it and what it saw last is still
    in the chat ``earlier`` (item 4060), else a new one."""
    kept: ChatSession | None = await asyncio.to_thread(read_chat, _chat_path(thread_id))
    found: ChatSession | None = None if kept is None else placed(kept, earlier)
    if found is not None and await server.has_session(found.session_id, directory):
        return found
    # A new session is sent the whole chat: it keeps what the kept one said of the run before it (stopped, tainted).
    return ChatSession(
        session_id=await server.create_session(directory, title),
        seen=0,
        stopped=kept is not None and kept.stopped,
        tainted=kept is not None and kept.tainted,
    )


async def _session_for(
    server: OpenCodeServer, run: RunRecord, directory: Path, title: str, earlier: list[Message]
) -> ChatSession:
    """The OpenCode session ``run`` works in: the chat's (:func:`_session`) for a run of the chat itself, a new one for
    a run another run handed its work to, a helper or an agent's job (item 2718, as Claude Code's, item 2475). That one
    neither resumes the chat's kept session nor leaves one behind (:func:`_keep_session`), and is sent the whole chat:
    its own job's, which a fresh chat has none of, or the earlier attempts of its work order's, which a return reads."""
    if run.parent_run_id is None:
        return await _session(server, run.thread_id, directory, title, earlier)
    return ChatSession(session_id=await server.create_session(directory, title), seen=0, stopped=False, tainted=False)


async def _keep_session(run: RunRecord, session: ChatSession) -> None:
    """Keep ``session`` as the chat's, unless ``run`` is one another run handed its work to: its session is its own and
    the chat's stays as it was (item 2718)."""
    if run.parent_run_id is None:
        await asyncio.to_thread(write_chat, _chat_path(run.thread_id), session)


async def _keep_marked(store: Store, run: RunRecord, session: ChatSession) -> None:
    """:func:`_keep_session` with the places it names marked in the chat as it is stored (item 4060)."""
    await _keep_session(run, marked(session, await store.load_messages(run.thread_id, 0)))


async def _let_session_go(run: RunRecord) -> None:
    """Forget the chat's session after a run of the chat failed in it (item 3752), as a run on the Claude plan does: it
    took the run's goal in, and what the agent did for it, and may be what broke. The next run starts a new session,
    told the chat once. A run another run handed its work to had a session of its own (:func:`_keep_session`)."""
    if run.parent_run_id is not None:
        return
    try:
        await asyncio.to_thread(forget_chat, run.thread_id)
    except OSError as error:
        # Called as a failure is on its way out, which this one may not replace.
        log.warning("opencode_session_not_forgotten", run_id=run.id, thread_id=run.thread_id, error=str(error))


async def _drop_door(server: OpenCodeServer, directory: Path, name: str) -> None:
    """Take Dot's tools of a run that ends away from OpenCode; a failure is logged, the run's own ending is what counts
    (a server started later has none of them in any case)."""
    try:
        await server.drop_mcp(directory, name)
    except OpenCodeError as error:
        log.warning("opencode_drop_tools_failed", door=name, error=error.message, context=error.context)


@asynccontextmanager
async def _dot_tools(bridge: ToolBridge, server: OpenCodeServer, directory: Path, door: Door) -> AsyncIterator[None]:
    """Dot's tools at ``door`` for the agents of ``directory`` while the block runs; nothing when it has none."""
    if not door.specs:
        yield
        return
    async with bridge.opened(door) as address:
        await server.add_mcp(directory, door.name, server_config(address, door))
        try:
            yield
        finally:
            await asyncio.shield(_drop_door(server, directory, door.name))


async def _server_of(runtime: Runtime, ref: ModelRef) -> OpenCodeProvider:
    provider: ChatProvider = await runtime.router.provider(ref.provider)
    if not isinstance(provider, OpenCodeProvider):
        raise OpenCodeError("the model's provider is not OpenCode's server", {"model": ref.label})
    return provider


async def _first_text(
    agent: AgentRun, opening: str, chat: ChatSession, earlier: list[Message], tools: Collection[str]
) -> str:
    """The run's first message to the agent: ``opening``, told that a stopped goal is over (:func:`after_stop`), after
    what the chat's session ``chat`` has not heard of the chat (:func:`teller`). When the opening's note goes on
    from a run whose steps this session did not take itself (``chat.run_id`` is not that run: a new session, or
    one kept from before it), the note's words about the conversation holding every step are corrected with what
    the session holds instead (:func:`steps_not_held_note`, item 4122); ``tools`` are the run's tools. The
    session that took those steps is sent the opening as it always has been."""
    handed_from: str | None = agent.opening.handed_from
    if handed_from is not None and chat.run_id != handed_from:
        opening = f"{opening}\n\n{steps_not_held_note(tools)}"
    tell: Teller = await teller(agent, agent.runtime.config.providers.claude_code)
    return tell(after_stop(opening, chat), await shown_messages(earlier[chat.seen :]))


def _outcome(follow: _Follow, answer: str, run: RunRecord) -> RunOutcome:
    """How the run ends. Failed when its limit was reached and the agent went on regardless, and when the agent's last
    reply was cut short, at the model's output limit or for a reason of the service's own, as Dot's own loop ends a run
    whose replies it cannot get whole (item 552); else done with the agent's last answer, or with a line that says it
    gave none."""
    if follow.over is not None:
        result: str = limit_result(follow.over, new_ledger(run.goal), "", answer)
        return RunOutcome(status="failed", result=result, needs="")
    if follow.finish in _CUT_SHORT:
        cut: str = f"{PREFIX_CUT_SHORT} and the run did not finish (the last one ended with '{follow.finish}')."
        return RunOutcome(status="failed", result=cut, needs="")
    ended: RunOutcome | None = None
    if follow.finished is not None:
        ended = ended_as(follow.finished, follow.finished.answer)
    elif follow.dropped is not None:
        ended = dropped_outcome(follow.dropped, follow.unanswered)
    if ended is not None:
        # As the agent's finish says (item 1695); a part a run asked for and not reached is handed back to that run
        # (item 2243).
        return handed_back_end(ended) if hands_back(ended, run) else ended
    return RunOutcome(status="done", result=answer or "OpenCode's agent finished without a closing message.", needs="")


def _without_browser(runtime: Runtime, tools: ToolRegistry) -> ToolRegistry:
    """``tools`` with the browser group left out while Settings › Access › Browser keeps every run off the browser
    (item 354), OpenCode's agent too; ``tools`` as they are while it is on."""
    if runtime.browser.config.enabled:
        return tools
    return ToolRegistry(tools={name: tool for name, tool in tools.tools.items() if group_of(name) != BROWSER_GROUP})


async def _emit_opening(agent: AgentRun) -> None:
    """Emit the opening events of ``agent``'s run before OpenCode's server and session start: the run it goes on from
    with its plan, as the other ways do (item 4365), and what the message came with, which stands under it at once
    (item 967)."""
    runtime: Runtime = agent.runtime
    run_id: str = agent.run.id
    if agent.opening.resumed is not None:
        await runtime.bus.emit(run_id, RESUMED_EVENT, resumed_event_data(agent.opening.resumed), True)
        if agent.opening.resumed.plan.steps:
            await runtime.bus.emit(run_id, PLAN_EVENT, plan_event_data(agent.opening.resumed.plan), True)
    if agent.opening.files:
        await runtime.bus.emit(run_id, ATTACHMENTS_EVENT, {"files": attachment_summary(agent.opening.files)}, True)


async def run_in_opencode(agent: AgentRun) -> RunOutcome:
    """Run ``agent``'s run as OpenCode's own agent (module docstring)."""
    started: float = time.monotonic()
    runtime: Runtime = agent.runtime
    run = agent.run
    await _emit_opening(agent)
    ref: ModelRef = parse_model_ref(run.model)
    provider: OpenCodeProvider = await _server_of(runtime, ref)
    # The agent works in the sandbox of the run's commands, a server of its own (item 677): outside yolo, and in every
    # mode for a run nobody started (item 2016); in free mode with its file rules left out (item 3479).
    server: OpenCodeServer = provider.server.confined(
        runtime.sandbox.for_run(run.approvals, agent.gate.unattended, free=runtime.approvals.free).commands
    )
    info: ModelInfo = await provider.model_info(ref.model)
    variant: str | None = effective_effort(info.efforts, run.effort or runtime.config.models.effort)
    directory: Path = runtime.workspace
    earlier: list[Message] = await runtime.store.load_messages(run.thread_id, 0)
    # Those Dot's own loop withholds from the run as it starts are left out here too (items 1063 and 1068).
    tools: ToolRegistry = await withheld_out(
        runtime, run, bridged_tools(runtime.registry, run, await agent_tools(runtime, run.agent_id)), ref.label
    )
    tools = _without_browser(runtime, tools)
    finished: list[FinishArgs] = []
    context: ToolContext = await tool_context(agent, ref, frozenset(tools.tools), None)
    calls: ChatCalls = ChatCalls(runtime.store, run.thread_id, context.output_chars, info.vision)
    kept: CallRunner = partial(_kept_call, calls, partial(bridged_call, tools, context, agent.gate))
    door: Door = new_door(
        door_name(run.thread_id),
        tuple(tool.spec for tool in tools.tools.values()),
        # OpenCode puts every tool of a server in its prompt: none is looked up.
        frozenset(),
        partial(_noting_finish, finished, partial(_seen_call, info.vision, kept)),
    )
    async with server.hold():
        await server.await_model(directory, ref.model)
        chat: ChatSession = await _session_for(
            server, run, directory, truncate_middle(" ".join(agent.opening.text.split()), _TITLE_CHARS), earlier
        )
        if resumes_tainted(chat, owners_words(run)):
            # The session holds what a tainted run read, and no word of the owner's starts this one (item 2434).
            agent.gate.taint()
        # The session keeps to its own chat's door: the tools of other chats' doors are hidden from its model.
        await server.keep_to(chat.session_id, session_rules(door.name))
        await server.use_model(chat.session_id, ref.model, variant)
        goal: Message = await message_with_attachments(
            runtime, run.thread_id, run.id, agent.opening.text, agent.opening.files, info.vision
        )
        # Dot's own system prompt and the notes under the message (item 1695), as a run on the plan has them.
        facts: PromptFacts = await prompt_facts(agent, ref, frozenset(tools.tools))
        inputs: PromptInputs = await run_prompt_inputs(agent, facts, door.specs)
        heard: list[Message] = earlier[: chat.seen]
        carried: str = "\n".join(message.content for message in heard if message.role == "user")
        noted: Message = await store_start(agent, goal, carried, inputs, turn_skills(facts))
        await server.instruct(
            chat.session_id,
            instruction_entries(
                prompt_sections(inputs),
                free_mode_line(runtime, agent.opening.picks.plan_first),
                harness_text(door.name, [spec.name for spec in door.specs], directory),
            ),
        )
        queue: asyncio.Queue[_Item] = asyncio.Queue()
        follow: _Follow = _Follow(
            agent=agent,
            server=server,
            session_id=chat.session_id,
            directory=directory,
            vision=info.vision,
            queue=queue,
            door=f"{door.name}_",
            silence_s=runtime.config.providers.opencode.silence_s,
            started=started,
            limits=limits_of(runtime.config.agent, run.mode),
            finishes=FINISH_TOOL in tools.tools,
            chat=calls,
            finished_calls=finished,
        )
        async with _dot_tools(provider.bridge, server, directory, door), server.events() as stream:
            pumps: tuple[asyncio.Task[None], ...] = (
                asyncio.create_task(_pump_events(stream, queue), name="opencode-events"),
                asyncio.create_task(follow.pump_inbox(), name="opencode-inbox"),
                asyncio.create_task(_pump_stop(agent.cancel, queue), name="opencode-stop"),
            )
            ended: bool = False
            opened: bool = False
            try:
                await follow.prompt(
                    await _first_text(agent, f"{goal.content}\n\n{noted.content}", chat, earlier, tools.tools),
                    _prompt_files(agent.opening.files, info.vision),
                )
                opened = True
                answer: str = await follow.follow()
                # An agent that went on past the run's limit is stopped; the run's own ending is the failure.
                ended = follow.over is None
            except (RunCancelled, asyncio.CancelledError):
                # Stopped (item 2434; a Stop sets the run's cancel and cancels its task, so either may come): the
                # session took the goal, its notes and each message sent since in (a prompt is the session's once
                # OpenCode accepts it, ``added`` counts those it accepted), and keeps them with what the agent did; the
                # next run goes on in it, told that this goal is no longer in force, and sends none of them again. A
                # stop before OpenCode accepted the goal leaves the chat's session as it was.
                if opened:
                    stopped: ChatSession = ChatSession(
                        session_id=chat.session_id,
                        seen=len(earlier) + 2 + follow.heard_after_opening,
                        stopped=True,
                        tainted=agent.gate.tainted,
                        run_id=run.id,
                    )
                    # To its end though a second cancel comes meanwhile, before the chat's next run reads it.
                    await uncancelled(_keep_marked(runtime.store, run, stopped))
                raise
            except Exception:
                if opened:
                    await _let_session_go(run)
                raise
            finally:
                follow.closing = True
                await follow.end_pumps(pumps)
                if not ended:
                    await asyncio.shield(_stop_agent(server, chat.session_id))
                await let_go(runtime, run.id, tuple(follow.asks))
        # The chat keeps what the run ends with (:meth:`_Follow.end_text`): the answer of the agent's finish when it
        # called one, as a run on the plan's does, a dropped finish's answer with the replies since it, else its
        # last answer; a line it wrote after a finish is often empty, and a later run would read nothing of the
        # answer (the pre-push review).
        closing: str = follow.end_text(answer)
        try:
            await runtime.store.append_messages(run.thread_id, [assistant_message(closing, None, ())])
            ended_in: ChatSession = ChatSession(
                session_id=chat.session_id,
                seen=len(earlier) + 3 + follow.since_opening,
                stopped=False,
                tainted=agent.gate.tainted,
                run_id=run.id,
            )
            await _keep_marked(runtime.store, run, ended_in)
        except Exception:
            # The run fails though its session holds the goal and the answer (item 3848).
            await _let_session_go(run)
            raise
    log.info("opencode_run_ended", run_id=run.id, session=chat.session_id, steps=follow.steps)
    follow.finished = finished[-1] if finished else None
    # A run that left the owner its questions waits on them, as on Dot's own loop and Claude Code (item 2130).
    # Its answers come as a new run, not into this one, so it does not hold for them (item 2888).
    return await asked_owner_end(agent, _outcome(follow, answer, run), False)


async def _kept_call(chat: ChatCalls, run: CallRunner, call: ToolCall) -> ToolResult:
    """A call of Dot's tool for the agent, kept in the chat with its result (item 4061)."""
    await chat.begins(call)
    result: ToolResult = await run(call)
    await chat.ended(call, result.text, result.images)
    return result


async def _seen_call(vision: bool, run: CallRunner, call: ToolCall) -> ToolResult:
    """A call of Dot's tool as the model can take its result (item 4097): one that reads no pictures (``vision``) gets
    the text, and that a picture was left out."""
    result: ToolResult = await run(call)
    if vision or not result.images:
        return result
    note: str = "[A picture was left out: this model reads none.]"
    return result.model_copy(update={"images": (), "text": f"{result.text}\n{note}"})


async def _noting_finish(finished: list[FinishArgs], run: CallRunner, call: ToolCall) -> ToolResult:
    """A call of Dot's tool for the agent, its finish noted in ``finished`` (item 1695): the run ends as the agent's
    last finish says, unless it called another of Dot's tools after it, which drops it."""
    # Cut before the call runs, so that its step's line holds no markup either (item 4042).
    call = call_without_markup(call)
    result: ToolResult = await run(call)
    if call.name == FINISH_TOOL and not result.is_error:
        finished.append(FinishArgs.model_validate(call.arguments))
    elif call.name != FINISH_TOOL:
        finished.clear()
    return result
