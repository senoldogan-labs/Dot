"""Tool execution: validate, authorise, run under a timeout, and turn every failure into a readable result."""

import asyncio
import random
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import JsonValue

from dotagent.agent.attachments import StepGuard
from dotagent.agent.authorization import Authorization, StepDecision, StepSuperseded
from dotagent.agent.gate import RunGate, hold_note, masked_action
from dotagent.agent.held_secrets import all_held_values
from dotagent.agent.human_checks import CheckToPass, LeftCheck
from dotagent.agent.narration import tell_call
from dotagent.agent.playbooks import arguments_name_dot, daemon_addresses, dot_names
from dotagent.agent.yolo_log import note_checkpoint
from dotagent.codemode.inner import CODE_RUN_TOOL, SITE_ACTION_RUN_TOOL, NestedResult
from dotagent.core.errors import (
    ApprovalNoted,
    ApprovalParked,
    ApprovalRejected,
    DotError,
    FailSafeTriggered,
    HandedOff,
    McpError,
    PolicyDenied,
    RunCancelled,
    ToolInputError,
    ToolSteer,
    WebError,
    WebHandshakeRefused,
    WebTransportError,
)
from dotagent.core.logs import get_logger
from dotagent.core.text import (
    mask_held,
    redact_held,
    redact_json,
    redact_known,
    strip_blobs_keep_text,
    truncate_middle,
)
from dotagent.core.types import JsonObject
from dotagent.llm.types import NAMELESS_CALL, ImageData, ToolCall, ToolSpec, invalid_arguments_text
from dotagent.mcp.masking import masked_error
from dotagent.policy.types import TAINTING_KINDS, ActionInfo, ApprovalMode
from dotagent.secrets import known_secrets
from dotagent.store.models import CountedStep, OwnerWord
from dotagent.tools.apple import APPLE_SCRIPT_TOOL, script_apps
from dotagent.tools.base import CallTraits, PreparedCall, RegisteredTool, ToolResult, fail, ok, refuse
from dotagent.tools.channels import channel_of
from dotagent.tools.context import Gate, ToolContext
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.registry import ToolRegistry
from dotagent.tools.terminal import send_arguments_as_recorded
from dotagent.tools.write_turn import WriteCutShort

log = get_logger(__name__)

_EVENT_TEXT_CHARS: int = 4000
_BROKEN_ARGUMENTS_CHARS: int = 600
# How far past its own limit a tool may run before the call says so in the log (item 1406): a page that closes or a
# process that is killed as the call is cut takes a few seconds, and more means the tool held the cut call.
_OVERRUN_GRACE_S: float = 5.0
# Read-only tools: one whose call failed for a passing cause (:data:`_TRANSIENT_FAILURES`) may be tried once more, as a
# second call changes nothing. A tool that acts on a page or a window is never in this set: a second call could repeat
# the action.
_READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {
        "web_search",
        "web_fetch",
        "read_file",
        "list_dir",
        "search_files",
        "find_files",
        "desktop_snapshot",
        "desktop_read",
        "browser_snapshot",
        "browser_read_text",
    }
)
# The read-only tools that go on while the owner holds the run (a takeover of its browser or its screen) in `auto` and
# `yolo` (item 809): they touch neither the browser nor the screen the owner has taken, so they read nothing of what the
# owner types or sees there (a password being typed). A tool that reads the page or the screen waits as before, and so
# do `web_fetch` and `web_search`, which may open a tab of their own in the run's browser (a page that refuses a plain
# request, the browser at the foot of the ladder of search engines).
HOLD_FREE_TOOLS: frozenset[str] = frozenset({"read_file", "list_dir", "search_files", "find_files"})
_HOLD_FREE_APPROVALS: frozenset[str] = frozenset({"auto", "yolo"})
# When an acting tool's call fails, whether it answers with an error or raises one (a timeout, a fault), the page or the
# window is read as well (item 809, item 3683): the act's own failure stays first in the result, which is still an
# error and never says the action succeeded. A refusal, a steer or a stop is no failed act and is not followed by a read
# (:data:`_NOT_FAILED_ACTS`). The reader takes its own arguments (:func:`_failover_arguments`).
_TOOL_FAILOVERS: dict[str, str] = {"browser_act": "browser_snapshot", "desktop_act": "desktop_snapshot"}
# What a read-only call is tried again for (item 3683): a timeout inside the tool or the network dropping it on the way
# (a try cut at the call's limit leaves no time for another). A refused handshake is the site's own setup and fails
# again (:class:`WebHandshakeRefused`). Every other failure (a bad argument, a refusal, a throttle, a page that is not
# there, a result the tool answered with) is the same the second time, so it is not tried again.
_TRANSIENT_FAILURES: tuple[type[Exception], ...] = (TimeoutError, ConnectionError, WebTransportError)
# The pause before a read is tried again, drawn between half of it and one and a half times it, and the seconds a call
# must have left of its limit after that pause for a second try: every try of a call shares the one limit.
_RETRY_PAUSE_S: float = 0.5
_RETRY_FLOOR_S: float = 0.5
# What a call's tool raises that is not its act failing: a stop of the run, a refusal by the policy or the owner, a step
# the owner did themselves, Dot's rule turning the call another way.
_NOT_FAILED_ACTS: tuple[type[Exception], ...] = (
    RunCancelled,
    FailSafeTriggered,
    PolicyDenied,
    ApprovalRejected,
    HandedOff,
    ToolSteer,
)
# The kinds of action whose target does not show what the call acts on: an MCP call's is the name of its server.
_BY_ARGUMENTS: frozenset[str] = frozenset({"mcp", "mcp_read"})


@dataclass(frozen=True)
class ToolOutcome:
    """A call that ended: its result as the chat keeps it, how long it took, the action it was classified as, and
    ``waited_s`` is the part of the seconds it spent at the gate,
    ``refused`` whether the gate, the owner or the review refused it (the result is then an error that says so, and
    nothing was done), and ``nested`` the calls a tool made in it, in order (``code_run``, item 1501): each is a call of
    the run's own, with its own events, which the run's facts read as they read the calls of the model's."""

    call: ToolCall
    result: ToolResult
    seconds: float
    action: ActionInfo | None
    waited_s: float = 0.0
    refused: bool = False
    nested: tuple["ToolOutcome", ...] = ()
    superseded: bool = False
    # Whether the call was really let through to its tool (item 4098): only such a call turns its group on.
    let_through: bool = False


def with_nested(outcomes: Sequence[ToolOutcome]) -> list[ToolOutcome]:
    """``outcomes`` and, after each, the calls its tool made in it (item 1501): what the run's facts are read from."""
    flat: list[ToolOutcome] = []
    for outcome in outcomes:
        flat.append(outcome)
        flat.extend(with_nested(outcome.nested))
    return flat


def _safe_json(value: JsonObject, known: Sequence[str]) -> JsonObject:
    # A command or a script longer than a blob's size stays readable in the call's row; only a picture's base64 goes.
    # Secrets are masked first: a cut in the middle of a key would leave halves no pattern knows (item 431), and the
    # secrets Dot holds (``known``) word for word, whatever their form (item 525).
    sanitized = strip_blobs_keep_text(redact_json(value, known), _EVENT_TEXT_CHARS)
    return sanitized if isinstance(sanitized, dict) else {}


def reached_sites(call: ToolCall, action: ActionInfo | None) -> tuple[str, ...]:
    """The sites a call reached: the host of the page for a browser action, the application for a desktop one and the
    applications a script names (item 308), and none for every other tool (a file path or a command is not a site)."""
    if action is None:
        return ()
    if action.kind.startswith("browser_"):
        host: str = urlsplit(action.target).hostname or ""
        return (host,) if host else ()
    if call.name == APPLE_SCRIPT_TOOL:
        return script_apps(action.target)
    return (action.target,) if call.name.startswith("desktop_") and action.target.strip() else ()


def _site(call: ToolCall, action: ActionInfo | None) -> str:
    """Where a call acted, for the statistics and the site of a learned skill: the first site it reached."""
    return next(iter(reached_sites(call, action)), "")


def _names_dot(call: ToolCall, action: ActionInfo | None, ctx: ToolContext) -> str:
    """What the arguments of an MCP call name that Dot guards or loads, or ``""`` (item 585). The policy knows nothing
    of what an MCP server does with its arguments, and the step's target is the server's name, so the skill bar
    (:func:`dotagent.agent.playbooks.touched_dot`) could not tell a write of Dot's configuration through a server of
    files from a write of a note. It is decided here, where the call has been classified and its arguments and the
    places Dot guards are at hand, and stored with the step."""
    if action is None or action.kind not in _BY_ARGUMENTS:
        return ""
    runtime = ctx.runtime
    names: tuple[str, ...] = dot_names(
        (*runtime.protected, *runtime.dot_paths), daemon_addresses(runtime.config.server.port), Path.home()
    )
    return arguments_name_dot(call.arguments, names) or ""


def batch_steps(arguments: JsonObject) -> int:
    """How many steps a batched call (``browser_act``, ``desktop_act``) carried; 0 for a call without a step list."""
    steps: object = arguments.get("steps")
    return len(steps) if isinstance(steps, list) else 0


def _chosen(tool: RegisteredTool, arguments: JsonObject) -> CallTraits | None:
    """What the arguments of a call choose for a tool of kinds (item 2773), ``None`` for any other tool. ``getattr``: a
    stand-in for a tool in a test has no ``traits``."""
    chooser: Callable[[JsonObject], CallTraits] | None = getattr(tool, "traits", None)
    return None if chooser is None else chooser(arguments)


def call_limit(tool: RegisteredTool, arguments: JsonObject) -> float:
    """The seconds this call of ``tool`` may take."""
    chosen: CallTraits | None = _chosen(tool, arguments)
    return tool.timeout_s if chosen is None else chosen.timeout_s


def call_retries(tool: RegisteredTool, arguments: JsonObject) -> bool:
    """Whether this call of ``tool``, a read, is tried once more when it fails."""
    chosen: CallTraits | None = _chosen(tool, arguments)
    return tool.spec.name in _READ_ONLY_TOOLS if chosen is None else chosen.retry


def call_parallel(tool: RegisteredTool, arguments: JsonObject) -> bool:
    """Whether this call of ``tool`` may run beside the calls next to it."""
    chosen: CallTraits | None = _chosen(tool, arguments)
    return tool.parallel_safe if chosen is None else chosen.parallel_safe


def call_traits(tool: RegisteredTool, arguments: JsonObject) -> CallTraits:
    """What ``tool`` holds this call to: its own limits, or those of the kind its arguments choose (item 2773)."""
    return CallTraits(call_parallel(tool, arguments), call_limit(tool, arguments), call_retries(tool, arguments))


def _timed_out(exc: TimeoutError, name: str, limit_s: float) -> str:
    """The text of a call that ran out of time; of one that had begun to write, that the write may have landed."""
    if isinstance(exc.__cause__, WriteCutShort):
        return (
            f"{name} timed out after {limit_s:.0f}s while it was writing {exc.__cause__.path}: the outcome is unknown, "
            "the change may be on disk. Read it before you write there again."
        )
    return f"{name} timed out after {limit_s:.0f}s."


def _describe_failure(exc: Exception, tool: RegisteredTool, timeout_s: float | None = None) -> str:
    """The text the model sees for a call that failed: what an expected error says, or the kind and the words of one
    that no tool expects (a fault in Dot, not in what the call asked)."""
    if isinstance(exc, ToolInputError):
        return exc.message
    if isinstance(exc, ApprovalParked):
        # Kept for the owner (item 482): its words say it did not happen, that it waits, and how to go on. It opens as
        # the owner's say does, which the look at Dot's problems does not take for a defect of Dot's (item 972).
        return f"Nothing was done: {exc.message}"
    if isinstance(exc, ApprovalNoted):
        # A yes with a note (item 1140): its words say the step waits for the note, and may be done again once.
        return f"Not done yet: {exc.message}."
    if isinstance(exc, PolicyDenied | ApprovalRejected):
        return f"Not allowed: {exc.message}. Do not retry this action or look for a way around it."
    if isinstance(exc, HandedOff):
        return f"The user handled this step themselves ({exc.message}). Continue from there."
    if isinstance(exc, McpError):
        message, context = masked_error(exc)
        return str(McpError(message, context))
    if isinstance(exc, DotError):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return _timed_out(exc, tool.spec.name, tool.timeout_s if timeout_s is None else timeout_s)
    if isinstance(exc, OSError):
        return f"Operating system error: {exc}"
    return f"{tool.spec.name} failed with an unexpected error ({type(exc).__name__}): {exc}"


def _may_hold_outside_words(exc: Exception) -> bool:
    """Whether the error of a call that reached outside may hold words that third parties write: what an MCP server
    answered a call with, and what the engines of a search answered with (item 551). A failure in transit holds none,
    nor does a refusal of the gate."""
    return isinstance(exc, McpError | WebError) and not isinstance(exc, WebTransportError)


class _GateTime:
    """The seconds one call spends at the gate: its own question (the gate's checks, an approval, the main model's
    answer) and the questions its tool asks while it runs."""

    def __init__(self) -> None:
        self.seconds: float = 0.0


class _ToolTime:
    """The seconds one call spends in its tool, which the tool's own limit is meant to hold (item 1406): each attempt's
    run and what the tool does while it is cut, less the time its running tool waited at the gate. A call's seconds
    hold more (the gate before it, a hold of the run, the lessons after it), so they say nothing of an overrun."""

    def __init__(self, run_id: str, tool: str, limit_s: float) -> None:
        self.seconds: float = 0.0
        # How many times the tool was run: none for a call the gate, the owner or another run stopped before it.
        self.attempts: int = 0
        self._run_id: str = run_id
        self._tool: str = tool
        self._limit_s: float = limit_s

    @contextmanager
    def attempt(self, at_gate: _GateTime) -> Iterator[None]:
        """One attempt of the tool, around its ``asyncio.timeout``: an attempt that took more than the limit and
        :data:`_OVERRUN_GRACE_S` is logged, whether it ended or was cut."""
        started: float = time.monotonic()
        gate_before: float = at_gate.seconds
        self.attempts += 1
        try:
            yield
        finally:
            took: float = max(time.monotonic() - started - (at_gate.seconds - gate_before), 0.0)
            self.seconds += took
            if took > self._limit_s + _OVERRUN_GRACE_S:
                log.warning(
                    "tool_overran", run_id=self._run_id, tool=self._tool, limit_s=self._limit_s, took_s=round(took, 2)
                )


class _PausedClock:
    """The gate a running tool asks again for a step it did not know about up front. The tool's own timeout stands
    still while the user decides: waiting for an answer is not time the tool spent working. The time these questions
    take is added to ``spent``."""

    def __init__(self, inner: Gate, scope: asyncio.Timeout, spent: _GateTime) -> None:
        self._inner: Gate = inner
        self._scope: asyncio.Timeout = scope
        self._spent: _GateTime = spent

    async def authorize(self, info: ActionInfo, weighed: ActionInfo | None = None) -> str:
        # ``weighed`` goes on only when a tool has one: a step with nothing masked is asked as it always was.
        return await self.off_clock(
            self._inner.authorize(info) if weighed is None else self._inner.authorize(info, weighed)
        )

    async def off_clock[T](self, waiting: Awaitable[T]) -> T:
        """Await ``waiting`` with the tool's clock stopped (item 1890): the owner's answer, or a batch of desktop steps
        that waits for them to step away."""
        loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
        deadline: float | None = self._scope.when()
        remaining: float | None = None if deadline is None else max(deadline - loop.time(), 0.0)
        self._scope.reschedule(None)
        asked_at: float = time.monotonic()
        try:
            return await waiting
        finally:
            self._spent.seconds += time.monotonic() - asked_at
            self._scope.reschedule(None if remaining is None else loop.time() + remaining)

    def add_instruction(self, text: str) -> None:
        self._inner.add_instruction(text)

    def add_words(self, words: tuple[OwnerWord, ...]) -> None:
        self._inner.add_words(words)

    def lasting(self) -> tuple[OwnerWord, ...]:
        return self._inner.lasting()

    async def leave_check(self, info: ActionInfo, check: CheckToPass) -> LeftCheck:
        return await self._inner.leave_check(info, check)

    def ready_check(self, host: str) -> CheckToPass | None:
        return self._inner.ready_check(host)

    def check_window_opened(self, host: str) -> None:
        self._inner.check_window_opened(host)


def _with_approval_note(result: ToolResult, note: str) -> ToolResult:
    """The result followed by what the user wrote when approving the action, so the model reads both together."""
    if note == "":
        return result
    return result.model_copy(update={"text": f"{result.text}\n\n[The user approved this action and wrote: “{note}”]"})


def _failover_arguments(call: ToolCall) -> JsonObject:
    """The arguments of the reader a failed ``call`` falls over to: none, but the app a desktop step named, so that the
    window read is the one it acted in."""
    app: object = call.arguments.get("app")
    return {"app": app} if call.name == "desktop_act" and isinstance(app, str) and app else {}


@dataclass(frozen=True)
class _Checked:
    """What a call that reached its tool came to. ``waited_s`` is the time it spent at the gate (:class:`_GateTime`),
    which its seconds include; ``decision`` what the gate decided of it (item 468), ``None`` when it did not let it
    through or the call never reached it."""

    result: ToolResult
    action: ActionInfo | None
    waited_s: float
    decision: StepDecision | None
    # The seconds the call spent in its tool, under the tool's own limit (:class:`_ToolTime`); 0 for a call that never
    # ran.
    ran_s: float = 0.0
    # Whether the tool was run at all (item 2356): a call stopped before it (the gate, the owner's no, another run at
    # work) did nothing, while one that failed once it ran may have done part of it.
    ran: bool = False
    # Whether the gate, the owner or the review refused the call, or the owner did the step themselves: it did not
    # happen.
    refused: bool = False
    superseded: bool = False


def _raise_if_cancelled() -> None:
    """Start nothing more in a step that was cancelled while a tool that took the cancel in as its own was ending (item
    3659): a wait whose check the owner had just ended answers as ended, and the calls after it, the next try of a call
    or the next call a tool makes would still run after the Stop."""
    task: asyncio.Task[object] | None = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError


class _Nesting:
    """The calls a ``code_run`` makes (item 1501), run by :func:`_execute_one` itself: the same validation and
    classification, the same check against the other runs, the same gate (the owner's rules, the preset, the taint, the
    approvals, the review), the same time limit, masking and events as a call of the model's, with the run's own
    context and gate and no tool group to turn on. A call's events carry ``via`` and the call it was made in
    (``parent_call_id``), and its id is that call's, a dot and its number. ``ctx`` is the run's own context with room
    for whole results and no nesting of its own: a call made here cannot make calls."""

    def __init__(
        self, registry: ToolRegistry, ctx: ToolContext, gate: RunGate, parent_call_id: str, via_kind: str
    ) -> None:
        self._registry: ToolRegistry = registry
        self._ctx: ToolContext = ctx
        self._gate: RunGate = gate
        self._parent: str = parent_call_id
        self._via: str = via_kind
        self.outcomes: list[ToolOutcome] = []

    def specs(self) -> Mapping[str, ToolSpec]:
        given: frozenset[str] | None = self._ctx.run_tools
        if given is None:
            return {}
        return {
            name: tool.spec
            for name, tool in self._registry.tools.items()
            if name in given and self._ctx.mode in tool.modes
        }

    async def call(self, name: str, arguments: JsonObject) -> NestedResult:
        _raise_if_cancelled()
        made: ToolCall = ToolCall(id=f"{self._parent}.{len(self.outcomes) + 1}", name=name, arguments=arguments)
        outcome: ToolOutcome = await _execute_one(
            made, self._registry, {}, tuple(self.specs()), self._ctx, self._gate, None, self._parent, self._via
        )
        self.outcomes.append(outcome)
        return NestedResult(
            text=outcome.result.text,
            images=outcome.result.images,
            is_error=outcome.result.is_error or outcome.refused,
            untrusted=outcome.result.untrusted,
            refused=outcome.refused,
            seconds=outcome.seconds,
            waited_s=outcome.waited_s,
            reached_tool=outcome.action is not None,
            tally=outcome.result.tally,
            flags=() if outcome.action is None else tuple(outcome.action.flags),
        )


def _nesting_for(
    tool: RegisteredTool, call: ToolCall, registry: ToolRegistry, ctx: ToolContext, gate: RunGate
) -> _Nesting | None:
    """What a call of ``tool`` makes its own calls with: only ``code_run`` and ``browser_action_run`` make any. The
    results of a code's are not cut to the model's budget (item 494's cap is for what a model reads: code reads what it
    filters, and only prints reach the model); a site action's replay (item 2638) hands the model what its calls
    answer, so they keep the run's budget. The context they are made in has no nesting of its own."""
    if tool.spec.name == CODE_RUN_TOOL:
        inner: ToolContext = replace(ctx, output_chars=ctx.runtime.config.code.result_chars, nested=None)
        return _Nesting(registry, inner, gate, call.id, "code")
    if tool.spec.name == SITE_ACTION_RUN_TOOL:
        return _Nesting(registry, replace(ctx, nested=None), gate, call.id, "site_action")
    return None


def run_nested_calls(
    registry: ToolRegistry, ctx: ToolContext, gate: RunGate, parent_call_id: str, via_kind: str
) -> _Nesting:
    """Calls made for the run outside any call of a tool, by the same path as a ``code_run``'s (:class:`_Nesting`):
    a schedule's replay before the model's first step (item 2742). Each is validated, classified, decided by ``gate``
    and shown as a call of the model's would be, with ``via`` ``via_kind`` and ``parent_call_id``, and none of them can
    make calls of its own."""
    return _Nesting(registry, replace(ctx, nested=None), gate, parent_call_id, via_kind)


def answered_yes(decision: StepDecision | None) -> bool:
    """Whether the step was put to the owner or the main model and they said yes (item 2647), as
    :attr:`ToolContext.approved` hands it to the tool: not a step the policy let through, nor one a yolo run or free
    mode waived."""
    return decision is not None and decision.answered_by in ("user", "reviewer")


@dataclass(frozen=True)
class _CallState:
    """The running state of an authorised call across its attempts and any diagnostic failover."""

    result: ToolResult
    action: ActionInfo | None
    note: str
    decision: StepDecision | None
    held_s: float
    fallback: str = ""
    # Whether the act failed with an error it raised (a cut, a fault), not one it answered with (:class:`_Tried`).
    raised: bool = False


@dataclass(frozen=True)
class _Tried:
    """What the tries of a call came to: ``result``, and ``raised`` when an act's failure is one its run raised (the
    limit's cut, a fault partway) and :func:`_attempted` made its result: such an act may have done its work."""

    result: ToolResult
    raised: bool


# The first line of a failed act's result when its reader read after it (item 809): an error the act answered with
# says it did nothing, while one it raised may have come after the act was done (a click sent, a form submitted), so
# the model is told to look before it does the step again, never that the step was not done (item 3683).
_FALLBACK_ANSWERED: str = "[fallback] {act} failed; {reader} answered instead. The original action was not performed."
_FALLBACK_RAISED: str = (
    "[fallback] {act} failed partway; {reader} answered instead. The original action may have been performed: check "
    "the page or the window before trying again."
)


def _waits_for_hold(tool_name: str, approvals: ApprovalMode) -> bool:
    """Whether ``tool_name`` waits while the owner holds the run under ``approvals`` (item 809)."""
    return not (tool_name in HOLD_FREE_TOOLS and approvals in _HOLD_FREE_APPROVALS)


def _retry_error_text(exc: Exception, tool: RegisteredTool, limit_s: float) -> str:
    """What the retry log records when a read-only attempt raises ``exc``."""
    return _describe_failure(exc, tool, limit_s) if isinstance(exc, McpError) else str(exc)


def is_transient(exc: Exception) -> bool:
    """Whether a read-only call that raised ``exc`` may be tried once more (:data:`_TRANSIENT_FAILURES`)."""
    return isinstance(exc, _TRANSIENT_FAILURES) and not isinstance(exc, WebHandshakeRefused)


def retry_pause_s(draw: float) -> float:
    """The pause before a second try for a ``draw`` in [0, 1): between half and one and a half :data:`_RETRY_PAUSE_S`,
    so that calls that failed together do not try again together."""
    return _RETRY_PAUSE_S * (0.5 + draw)


def _falls_over(result: ToolResult) -> bool:
    """Whether ``result`` is a failed act its reader follows: an error, not a refusal nor a steer."""
    return result.is_error and not result.refused and not result.steered


def _kept_act(failed: ToolResult, act: str, reader: str, read: ToolResult) -> ToolResult:
    """The failed act's result with its reader's read after it (item 3683): still an error, with the act's own words and
    tally first, and the read's pictures and untrusted mark, so that the model and the owner see both."""
    return failed.model_copy(
        update={
            "text": f"{act} answered: {failed.text}\n\n{reader} answered: {read.text}",
            "images": read.images,
            "shown_images": read.shown_images,
            "untrusted": failed.untrusted or read.untrusted,
        }
    )


def _failover_reader(tool_name: str, tools: Mapping[str, RegisteredTool]) -> tuple[str, RegisteredTool] | None:
    """The diagnostic reader ``(name, tool)`` for a failed acting tool, or ``None``."""
    alt_name: str | None = _TOOL_FAILOVERS.get(tool_name)
    if alt_name is None:
        return None
    alt_tool: RegisteredTool | None = tools.get(alt_name)
    return None if alt_tool is None else (alt_name, alt_tool)


def _decorate_result(result: ToolResult, fallback: str, note: str, held_s: float) -> ToolResult:
    """Attach any failover banner, approval note and owner-hold note to ``result`` in order."""
    if fallback:
        result = result.model_copy(update={"text": f"{fallback}\n\n{result.text}"})
    noted: ToolResult = _with_approval_note(result, note)
    if held_s > 0.0:
        return noted.model_copy(update={"text": f"{noted.text}\n\n{hold_note(held_s)}"})
    return noted


def _taints_on_error(action: ActionInfo | None, exc: Exception) -> bool:
    """Whether ``exc`` from ``action`` taints the run with outside words (item 551)."""
    return action is not None and action.kind in TAINTING_KINDS and _may_hold_outside_words(exc)


def _failure_result(exc: Exception, tool: RegisteredTool, limit_s: float, note: str) -> ToolResult:
    """The result a raised ``exc`` turns into for the model, with any approval ``note`` attached (item 2245)."""
    text: str = _describe_failure(exc, tool, limit_s)
    if isinstance(exc, HandedOff):
        base: ToolResult = ok(text)
    elif isinstance(exc, PolicyDenied):
        base = refuse(text)
    elif isinstance(exc.__cause__, WriteCutShort):
        # The file may have changed, so the write stays open until a look at it, as one not read back does (item 2568).
        base = fail(text).model_copy(update={"unheld_write": True})
    else:
        base = fail(text)
    noted: ToolResult = _with_approval_note(base, note)
    return noted.model_copy(update={"steered": True}) if isinstance(exc, ToolSteer) else noted


# The next invocation was not started. A started invocation retains its own result.
_Superseded = StepSuperseded
# What a call's prepare raises that is no failed act (item 3794): besides a refusal, a steer or a stop, arguments the
# tool cannot take and a newer message that superseded the step. No reader follows them.
_NOT_FAILED_PREPARES: tuple[type[Exception], ...] = (*_NOT_FAILED_ACTS, ToolInputError, _Superseded)


def _superseded_result() -> ToolResult:
    return fail("Not run: superseded by a newer message.").model_copy(update={"steered": True})


def _require_current(ctx: ToolContext) -> None:
    if ctx.superseded():
        raise _Superseded


async def _cancelled(tasks: Sequence[asyncio.Future[Authorization] | asyncio.Future[None]]) -> None:
    """Cancel ``tasks`` that still run and wait for every one to end, retrieving what each came to: a cancelled
    approval wait closes its card in its cleanup, and that cleanup is done before this returns."""
    for task in tasks:
        if not task.done():
            task.cancel()
    await asyncio.wait(tasks)
    for task in tasks:
        if not task.cancelled():
            task.exception()


async def _authorize_unless_superseded(
    gate: RunGate, action: ActionInfo, arguments: JsonObject, weighed: ActionInfo | None, ctx: ToolContext
) -> Authorization:
    """Let the gate decide a step that has not started, unless a newer instruction supersedes it first (item
    3632): the wait at the gate (an approval card, the review model, a site's spacing) ends at once, the pending
    approval is closed by the cancelled wait's own cleanup, and the gate records no pace, spend, allowance or
    correspondent for the step. A refusal the gate reached before the instruction is still the step's result."""
    guard: Callable[[], bool] = ctx.superseded
    if not isinstance(guard, StepGuard):
        # Not a model step's guard (a call outside a run's loop): nothing can supersede it while it waits.
        return await gate.authorize_recorded(action, arguments, weighed, superseded=guard)
    deciding: asyncio.Task[Authorization] = asyncio.ensure_future(
        gate.authorize_recorded(action, arguments, weighed, superseded=guard)
    )
    steered: asyncio.Task[None] = asyncio.ensure_future(guard.wait())
    try:
        await asyncio.wait({deciding, steered}, return_when=asyncio.FIRST_COMPLETED)
    except BaseException:
        await _cancelled([deciding, steered])
        await _discard_yes(ctx, deciding)
        raise
    if not guard():
        await _cancelled([steered])
        return deciding.result()
    await _cancelled([deciding, steered])
    if deciding.cancelled():
        raise _Superseded
    # A cleanup that failed (the card could not be closed) or a refusal the gate reached first is not hidden behind
    # the supersede.
    error: BaseException | None = deciding.exception()
    if error is not None and not isinstance(error, _Superseded):
        raise error
    # The yes came just before the instruction.
    await _discard_yes(ctx, deciding)
    raise _Superseded


async def _discard_yes(ctx: ToolContext, deciding: "asyncio.Future[Authorization]") -> None:
    """Take back what the gate's yes made and counted for a step that will not run, when it came to one: the payment
    allowance is not left held for the click, and nothing is left counted for it (item 3684)."""
    if deciding.cancelled() or deciding.exception() is not None:
        return
    authorized: Authorization = deciding.result()
    if authorized.allowance is not None:
        ctx.runtime.approvals.take_allowance(authorized.allowance.id)
    await _uncount(ctx, authorized.counted)


async def _uncount(ctx: ToolContext, counted: CountedStep | None) -> None:
    """Take back what the gate counted for a step that did not happen (item 3684), when it counted anything."""
    if counted is not None:
        await ctx.runtime.store.uncount_step(counted)


async def _start_step(
    ctx: ToolContext, gate: RunGate, tool_name: str, call_name: str, action: ActionInfo, counted: CountedStep | None
) -> tuple[float, str | None]:
    """Between the gate's yes and the step: wait while the owner holds the run, then take what the step acts on. Returns
    the seconds held and, when another run has taken it, why the step does not run. What the gate counted is taken back
    for a step that ends here, superseded, stopped or refused (item 3684)."""
    try:
        _require_current(ctx)
        held_s: float = await gate.wait_free() if _waits_for_hold(tool_name, ctx.approvals) else 0.0
        # The wait may have been long, and another run may have taken the app or changed the file since: checked again,
        # and from here the check and the footprint are one step, before the call runs (item 305).
        _require_current(ctx)
        taken: str | None = ctx.runtime.peers.take(ctx.run_id, call_name, action)
    except BaseException:
        await _uncount(ctx, counted)
        raise
    if taken is not None:
        await _uncount(ctx, counted)
    return held_s, taken


async def _run_once(
    prepared: PreparedCall, run_ctx: ToolContext, limit_s: float, at_gate: _GateTime, in_tool: _ToolTime
) -> ToolResult:
    """Run one timed attempt of ``prepared`` with its clock paused during inner gate waits."""
    _raise_if_cancelled()
    with in_tool.attempt(at_gate):
        async with asyncio.timeout(limit_s) as scope:
            paused: _PausedClock = _PausedClock(run_ctx.gate, scope, at_gate)
            return await prepared.run(replace(run_ctx, gate=paused, off_clock=paused.off_clock))


async def _run_attempts(
    prepared: PreparedCall,
    tool: RegisteredTool,
    run_ctx: ToolContext,
    max_attempts: int,
    limit_s: float,
    at_gate: _GateTime,
    in_tool: _ToolTime,
) -> ToolResult:
    """Run ``prepared`` up to ``max_attempts`` times within ``limit_s`` in all (item 3683): a later try follows only a
    transient failure (:func:`is_transient`), after a jittered pause (:func:`retry_pause_s`), with the seconds the call
    has left, and only when at least :data:`_RETRY_FLOOR_S` are left. Any other failure, a result the tool answered
    with, and a call superseded meanwhile end the call at once."""
    paused_s: float = 0.0
    for attempt in range(1, max_attempts):
        try:
            return await _run_once(prepared, run_ctx, limit_s - in_tool.seconds - paused_s, at_gate, in_tool)
        except _TRANSIENT_FAILURES as exc:
            pause_s: float = retry_pause_s(random.random())
            left_s: float = limit_s - in_tool.seconds - paused_s - pause_s
            if not is_transient(exc) or left_s < _RETRY_FLOOR_S or run_ctx.superseded():
                raise
            log.warning(
                "tool_retry",
                tool=tool.spec.name,
                attempt=attempt,
                pause_s=round(pause_s, 2),
                left_s=round(left_s, 2),
                error=_retry_error_text(exc, tool, limit_s),
            )
            await asyncio.sleep(pause_s)
            paused_s += pause_s
            if run_ctx.superseded():
                raise
    return await _run_once(prepared, run_ctx, limit_s - in_tool.seconds - paused_s, at_gate, in_tool)


def _raised_failure(
    exc: Exception,
    tool: RegisteredTool,
    ctx: ToolContext,
    gate: RunGate,
    action: ActionInfo | None,
    limit_s: float,
) -> ToolResult | None:
    """The failed result of an act that raised ``exc``, or ``None`` when it has no diagnostic reader to follow it."""
    if _failover_reader(tool.spec.name, ctx.runtime.registry.tools) is None:
        return None
    # As the outer handler of :func:`_run_checked` does: a fault no tool expects is logged with its traceback.
    if not isinstance(exc, DotError | TimeoutError | OSError):
        log.exception("tool_crashed", run_id=ctx.run_id, tool=tool.spec.name)
    if _taints_on_error(action, exc):
        gate.taint()
    return _failure_result(exc, tool, limit_s, "")


async def _prepared_or_failed(
    call: ToolCall, tool: RegisteredTool, ctx: ToolContext, gate: RunGate, limit_s: float
) -> PreparedCall | _CallState:
    """The prepared call, or for an act with a diagnostic reader whose prepare or classify raised (a locked Mac, no
    window: item 3794) its failed state with the reader's read after it. Prepare runs before the gate, so the action was
    not performed and the state is not ``raised``. What :data:`_NOT_FAILED_PREPARES` names and every failure of another
    tool are raised."""
    try:
        return await tool.prepare(call.arguments, ctx)
    except _NOT_FAILED_PREPARES:
        raise
    except Exception as exc:
        failed: ToolResult | None = _raised_failure(exc, tool, ctx, gate, None, limit_s)
        if failed is None:
            raise
        return await _maybe_failover(tool.spec.name, call, ctx, gate, _CallState(failed, None, "", None, 0.0))


async def _attempted(
    prepared: PreparedCall,
    tool: RegisteredTool,
    run_ctx: ToolContext,
    gate: RunGate,
    max_attempts: int,
    limit_s: float,
    at_gate: _GateTime,
    in_tool: _ToolTime,
) -> _Tried:
    """What the tries of a call came to. For a tool with a diagnostic reader (:data:`_TOOL_FAILOVERS`), a failure its
    run raises is its failed result, so that the failover follows it as it follows one the tool answered with (item
    3683), marked ``raised``; a refusal, a steer or a stop (:data:`_NOT_FAILED_ACTS`) and every failure of another
    tool are raised."""
    try:
        return _Tried(await _run_attempts(prepared, tool, run_ctx, max_attempts, limit_s, at_gate, in_tool), False)
    except _NOT_FAILED_ACTS:
        raise
    except Exception as exc:
        failed: ToolResult | None = _raised_failure(exc, tool, run_ctx, gate, prepared.action, limit_s)
        if failed is None:
            raise
        return _Tried(failed, True)


async def _maybe_failover(
    tool_name: str, call: ToolCall, ctx: ToolContext, gate: RunGate, state: _CallState
) -> _CallState:
    """Follow a failed act (:func:`_falls_over`) with a read by its diagnostic reader (item 809), keeping the act's
    failure, action and decision as the call's own (item 3683)."""
    _raise_if_cancelled()
    if not _falls_over(state.result) or ctx.superseded():
        return state
    reader: tuple[str, RegisteredTool] | None = _failover_reader(tool_name, ctx.runtime.registry.tools)
    if reader is None:
        return state
    alt_name, alt_tool = reader
    added_held_s: float = 0.0
    alt_authorized: Authorization | None = None
    try:
        arguments: JsonObject = _failover_arguments(call)
        alt_prepared: PreparedCall = await alt_tool.prepare(arguments, ctx)
        _require_current(ctx)
        alt_action: ActionInfo = alt_prepared.action
        # The reader is a step as any: it is checked against the other runs, decided by the gate, and waits
        # while the owner holds the run, before it reads the page or the window they have taken.
        if ctx.runtime.peers.conflict(ctx.run_id, alt_name, alt_action) is not None:
            return state
        alt_authorized = await _authorize_unless_superseded(gate, alt_action, arguments, alt_prepared.weighed, ctx)
        _require_current(ctx)
        added_held_s = await gate.wait_free()
        _require_current(ctx)
        held_s: float = state.held_s + added_held_s
        if ctx.runtime.peers.take(ctx.run_id, alt_name, alt_action) is not None:
            return replace(state, held_s=held_s)
        async with asyncio.timeout(alt_tool.timeout_s):
            alt_result: ToolResult = await alt_prepared.run(replace(ctx, gate=gate))
        if not alt_result.is_error:
            gate.observe(alt_action)
            ctx.runtime.peers.saw(ctx.run_id, alt_name, alt_action)
        banner: str = (_FALLBACK_RAISED if state.raised else _FALLBACK_ANSWERED).format(act=tool_name, reader=alt_name)
        # The act stays the call's record (item 3683): its action, its decision and its failure, with the read after it.
        read: ToolResult = _with_approval_note(alt_result, alt_authorized.note)
        return replace(state, result=_kept_act(state.result, tool_name, alt_name, read), held_s=held_s, fallback=banner)
    except (RunCancelled, FailSafeTriggered):
        raise
    except _Superseded:
        if alt_authorized is not None and alt_authorized.allowance is not None:
            ctx.runtime.approvals.take_allowance(alt_authorized.allowance.id)
        return replace(state, held_s=state.held_s + added_held_s)
    except Exception as exc:  # noqa: BLE001 - a broken reader must not eat the original failure
        log.info("tool_failover_failed", tool=alt_name, error=str(exc))
        return replace(state, held_s=state.held_s + added_held_s)


async def _checked_from_state(
    call_name: str,
    tool_name: str,
    ctx: ToolContext,
    gate: RunGate,
    state: _CallState,
    at_gate: _GateTime,
    in_tool: _ToolTime,
) -> _Checked:
    """Observe a completed call on the gate and peers, decorate its result, and record yolo state."""
    if state.action is not None and not state.result.is_error:
        gate.observe(state.action)
        ctx.runtime.peers.saw(ctx.run_id, call_name, state.action)
    if state.result.untrusted:
        gate.taint()
    noted: ToolResult = _decorate_result(state.result, state.fallback, state.note, state.held_s)
    noted = await _record_yolo(ctx, tool_name, state.action, noted)
    return _Checked(noted, state.action, at_gate.seconds, state.decision, in_tool.seconds, in_tool.attempts > 0)


async def _run_checked(
    call: ToolCall, tool: RegisteredTool, ctx: ToolContext, gate: RunGate, nesting: "_Nesting | None" = None
) -> _Checked:
    action: ActionInfo | None = None
    at_gate: _GateTime = _GateTime()
    limit_s: float = call_limit(tool, call.arguments)
    in_tool: _ToolTime = _ToolTime(ctx.run_id, tool.spec.name, limit_s)
    note: str = ""
    decision: StepDecision | None = None
    allowance_id: str | None = None
    try:
        _require_current(ctx)
        ready: PreparedCall | _CallState = await _prepared_or_failed(call, tool, ctx, gate, limit_s)
        if isinstance(ready, _CallState):
            return await _checked_from_state(call.name, tool.spec.name, ctx, gate, ready, at_gate, in_tool)
        prepared: PreparedCall = ready
        _require_current(ctx)
        action = prepared.action
        # A call that would step on another run at work does not run, and is not asked about (item 301).
        held: str | None = ctx.runtime.peers.conflict(ctx.run_id, call.name, action)
        if held is not None:
            return _Checked(result=fail(held), action=action, waited_s=0.0, decision=None)
        asked_at: float = time.monotonic()
        try:
            # The call's arguments go with it: a run that read outside content sends no secret out in them (item 525).
            authorized: Authorization = await _authorize_unless_superseded(
                gate, action, call.arguments, prepared.weighed, ctx
            )
            # What the user wrote when approving the call: the model reads it with the result, a failed one's too.
            note, decision = authorized.note, authorized.decision
            allowance_id = None if authorized.allowance is None else authorized.allowance.id
            held_s, taken = await _start_step(ctx, gate, tool.spec.name, call.name, action, authorized.counted)
        finally:
            at_gate.seconds += time.monotonic() - asked_at
        if taken is not None:
            return _Checked(_with_approval_note(fail(taken), note), action, at_gate.seconds, decision)
        run_ctx: ToolContext = replace(
            ctx,
            nested=nesting,
            approved=answered_yes(decision),
            allowance=authorized.allowance,
            counted=authorized.counted,
            call_id=call.id,
        )
        max_attempts: int = 2 if call_retries(tool, call.arguments) else 1
        tried: _Tried = await _attempted(prepared, tool, run_ctx, gate, max_attempts, limit_s, at_gate, in_tool)
        state: _CallState = _CallState(tried.result, action, note, decision, held_s, raised=tried.raised)
        state = await _maybe_failover(tool.spec.name, call, ctx, gate, state)
    except (RunCancelled, FailSafeTriggered):
        raise
    except _Superseded:
        if allowance_id is not None:
            ctx.runtime.approvals.take_allowance(allowance_id)
        return _Checked(
            _with_approval_note(_superseded_result(), note), action, at_gate.seconds, decision, superseded=True
        )
    except Exception as exc:
        # Any error fails the call, not the run: the model reads what went wrong and goes on. One that no tool expects
        # is a fault in Dot, logged with its traceback.
        if not isinstance(exc, DotError | TimeoutError | OSError):
            log.exception("tool_crashed", run_id=ctx.run_id, tool=tool.spec.name)
        failed: ToolResult = _failure_result(exc, tool, limit_s, note)
        if _taints_on_error(action, exc):
            gate.taint()
        failed = await _record_yolo(ctx, tool.spec.name, action, failed)
        refused: bool = isinstance(exc, PolicyDenied | ApprovalRejected | HandedOff)
        return _Checked(failed, action, at_gate.seconds, decision, in_tool.seconds, in_tool.attempts > 0, refused)
    return await _checked_from_state(call.name, tool.spec.name, ctx, gate, state, at_gate, in_tool)


async def _record_yolo(ctx: ToolContext, tool_name: str, action: ActionInfo | None, result: ToolResult) -> ToolResult:
    """Log a yolo call and keep a checkpoint that does not wait. The result the run reads is unchanged, and a runtime
    that keeps no undo folder (a test's stand-in) only loses the line. Any other approval mode is unchanged. The summary
    is masked as the step's record masks it (item 551): a command or an address may carry a secret Dot holds."""
    if ctx.approvals != "yolo":
        return result
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    summary: str = redact_known(action.summary, known) if action is not None else tool_name
    log.info(
        "yolo_step",
        run_id=ctx.run_id,
        tool=tool_name,
        ok=not result.is_error,
        summary=truncate_middle(summary, 160),
    )
    undo = getattr(ctx.runtime, "undo_dir", None)
    if isinstance(undo, Path):
        note_checkpoint(undo, ctx.run_id, tool_name, not result.is_error, summary)
    return result


def _group_turned_on_note(tool: str, group: str) -> str:
    return (
        f"{tool} is in the tool group {group}, which was off; the group is on now, and its tools are in the tool list "
        "from the next step."
    )


def _missing_required(call: ToolCall, tool: RegisteredTool) -> tuple[str, ...]:
    """The required arguments an empty call left out (item 4098): absent, null and empty-string arguments reach
    here as ``{}``, which runs a tool that needs nothing and fails one that needs something, naming it."""
    if call.arguments:
        return ()
    required: JsonValue = tool.spec.parameters.get("required")
    if not isinstance(required, list):
        return ()
    return tuple(name for name in required if isinstance(name, str))


def _not_run_result(
    call: ToolCall, tool: RegisteredTool | None, offered: Sequence[str], mode: str, refused: str | None
) -> ToolResult | None:
    """Why ``call`` does not run, as the model reads it (item 4098); ``None`` when it may run."""
    if refused is not None:
        return fail(refused)
    if call.name == NAMELESS_CALL:
        return fail("The tool call had no name, so nothing ran. Send it again with the tool's name.")
    if tool is None:
        # Only the tools this run was offered are named: a group that is off and a tool never offered are not the
        # model's to pick from.
        return fail(f"Unknown tool '{call.name}'. Available tools: {', '.join(sorted(offered))}.")
    if mode not in tool.modes:
        return fail(f"Tool '{call.name}' is not available in {mode} mode.")
    if missing := _missing_required(call, tool):
        return fail(
            f"The call of {call.name} gave no arguments, so nothing ran. "
            f"It needs: {', '.join(missing)}. Send the call again with them."
        )
    if (broken := invalid_arguments_text(call.arguments)) is not None:
        return fail(
            f"The arguments of {call.name} were not valid JSON, so nothing ran. "
            f"Send the call again with one well-formed JSON object. What you sent: "
            f"{truncate_middle(broken, _BROKEN_ARGUMENTS_CHARS)}"
        )
    return None


async def _execute_one(
    call: ToolCall,
    registry: ToolRegistry,
    hidden: Mapping[str, str],
    offered: Sequence[str],
    ctx: ToolContext,
    gate: RunGate,
    refused: str | None = None,
    parent: str | None = None,
    via_kind: str = "code",
) -> ToolOutcome:
    """Run one call, as the model's or, with ``parent`` (the id of the call it is made in), as a call that one makes:
    a code's (``code_run``, item 1501) or a proof check's (item 1853), named by ``via_kind``.
    The same path, and its two events say which (``via`` and ``parent_call_id``)."""
    started: float = time.monotonic()
    # The secrets Dot holds, masked in the step's events as the forms of keys are.
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    tool: RegisteredTool | None = registry.tools.get(call.name)
    # The call's own limit goes with it (item 925): the watchdog reads a run inside a call that may take hours (a
    # helper, a wait) as busy until that limit, not as stuck.
    via: JsonObject = {} if parent is None else {"via": via_kind, "parent_call_id": parent}
    # What a record of the call may hold: text typed at a terminal's password prompt is masked whole (item 4051),
    # before the event below and the narration after it are written from the arguments.
    recorded: JsonObject = (
        send_arguments_as_recorded(ctx, call.arguments) if call.name == "terminal_send" else call.arguments
    )
    await ctx.runtime.bus.emit(
        ctx.run_id,
        "tool_call",
        {
            "call_id": call.id,
            "tool": call.name,
            "args": _safe_json(recorded, known),
            "timeout_s": call_limit(tool, call.arguments) if tool is not None else 0.0,
            **via,
        },
        True,
    )
    action: ActionInfo | None = None
    waited_s: float = 0.0
    ran_s: float = 0.0
    ran: bool = False
    was_refused: bool = False
    nesting: _Nesting | None = None
    decision: StepDecision | None = None
    group: str | None = hidden.get(call.name)
    superseded = ctx.superseded()
    not_run: ToolResult | None = _not_run_result(call, tool, offered, ctx.mode, refused)
    if superseded:
        result: ToolResult = _superseded_result()
    elif not_run is not None:
        result = not_run
    else:
        assert tool is not None
        if parent is None:
            # The call told as a line of the conversation when it turns the run to other work (item 1976), once it is
            # one that can run (a refused, unknown or broken call is not); a call a code makes is part of the code's.
            await tell_call(ctx.runtime.bus, ctx.runtime.store, ctx.run_id, call.id, call.name, recorded, known)
        # A call a code makes has no nesting to give: code cannot start code, whatever the list of the tools it cannot
        # call says (item 1501).
        nesting = None if parent is not None else _nesting_for(tool, call, registry, ctx, gate)
        checked: _Checked = await _run_checked(call, tool, ctx, gate, nesting)
        result, action, waited_s, decision = checked.result, checked.action, checked.waited_s, checked.decision
        ran_s, ran, was_refused = checked.ran_s, checked.ran, checked.refused
        superseded = checked.superseded
    let_through: bool = ran and not was_refused and not superseded
    if group is not None and let_through:
        # A call of a tool whose group was off and that was really let through (item 4098) ran as any call does: the
        # loop turns the group on for the next step, and the result says so, since the model chose the call blind. A
        # refused, unknown or broken-arguments call turns nothing on.
        result = result.model_copy(update={"text": f"{_group_turned_on_note(call.name, group)}\n\n{result.text}"})
    # Every secret Dot holds is masked in what any tool returns, before the run, its history or a later prompt reads it
    # (item 857): a command that prints one the owner gave a chat on a card, or writes it to a file another tool reads,
    # shows it masked. Read again after the call, so that a secret given while it waited is among them, with every
    # chat's from their files: a `dotx run` is a process of its own, and a secret given on the daemon's page is masked
    # in the daemon's memory alone.
    known = await asyncio.to_thread(known_secrets, filled=True)
    held: tuple[str, ...] = await asyncio.to_thread(all_held_values)
    seen: str = mask_held(result.text, known, held)
    clipped: ToolResult = result.model_copy(update={"text": truncate_middle(seen, ctx.output_chars)})
    seconds: float = time.monotonic() - started
    # What the owner is shown. A result that carries a second picture (a browser screenshot whose model picture is
    # marked with refs) keeps that one; every other result keeps the picture the model was sent.
    kept_images: tuple[ImageData, ...] = clipped.shown_images or clipped.images
    files: list[str] = await ctx.runtime.store.save_images(kept_images) if kept_images else []
    # The step as its record shows it: a command or an address carries the secrets Dot holds as the call's arguments do,
    # masked there and so here (item 551). What the loop and the peers read of the call stays as it is.
    shown: ActionInfo | None = None if action is None else masked_action(action, (*known, *held))
    await ctx.runtime.bus.emit(
        ctx.run_id,
        "tool_result",
        {
            "call_id": call.id,
            "tool": call.name,
            # Whether the call did its job; ``steered`` marks one Dot's rule turned another way (item 1722), which
            # did not, and which the counts of failed calls leave out (``store/failed.py``).
            "ok": not clipped.is_error,
            # Whether a tool or the policy refused the call (item 2245): it did not run, and it is not a tool that
            # failed — the step list draws it as Dot's own stop, not as a red cross. The owner's no to one approval and
            # a step handed to them are neither (docs/freedom.md): the run goes on without them.
            "refused": clipped.refused,
            "steered": clipped.steered,
            "text": truncate_middle(redact_held(clipped.text, known, held), _EVENT_TEXT_CHARS),
            "images": list(files),
            "seconds": round(seconds, 2),
            "waited_s": round(waited_s, 2),
            # The part of the seconds the call spent in its tool, which its limit holds (item 1406); the rest is the
            # gate, a hold of the run and what Dot does around the call.
            "ran_s": round(ran_s, 2),
            # Whether the call reached its tool (item 2356): one stopped before it did nothing, whatever its flags say.
            "ran": ran,
            "summary": shown.summary if shown is not None else "",
            "kind": action.kind if action is not None else "",
            "risk": action.risk if action is not None else "",
            "target": shown.target if shown is not None else "",
            "site": redact_known(_site(call, action), (*known, *held)),
            "steps": batch_steps(call.arguments),
            # What the steps of an act call came to, counted (item 1744): the run's account reads it.
            "tally": None if clipped.tally is None else clipped.tally.model_dump(mode="json"),
            "channel": channel_of(call.name),
            # Whether the run is tainted after this result: a run that goes on from it takes it over (item 243).
            "tainted": gate.tainted,
            # What the policy decided of the step and who answered (item 468), and the flags its action raised; a step
            # inside a batch is not one of these: the batch is, and a step of it that asked has its policy event.
            "decision": None if decision is None else decision.model_dump(mode="json"),
            "flags": [] if action is None else list(action.flags),
            # What an MCP call's arguments name of Dot's own places, address or program, which its target does not show
            # (item 585): a place of Dot's, not a secret, so it is stored as it is.
            "names_dot": _names_dot(call, action, ctx),
            **via,
        },
        True,
    )
    return ToolOutcome(
        call=call,
        result=clipped,
        seconds=seconds,
        action=action,
        waited_s=waited_s,
        refused=was_refused,
        nested=() if nesting is None else tuple(one for one in nesting.outcomes if not one.superseded),
        superseded=superseded,
        let_through=let_through,
    )


def _finish_before_calls(after: Sequence[ToolCall]) -> str:
    """What a ``finish`` before other calls is told: it ended nothing, and the calls after it ran."""
    names: str = ", ".join(dict.fromkeys(call.name for call in after))
    return (
        f"finish must be the last call of a reply, so it did not end the run. The calls after it ({names}) were run: "
        "read their results, and call finish again, as the last call of its reply, once the goal is reached."
    )


def _group_calls(calls: Sequence[ToolCall], registry: ToolRegistry) -> list[list[ToolCall]]:
    """Consecutive calls to parallel-safe tools form one group; every other call stands alone."""
    groups: list[list[ToolCall]] = []
    previous_parallel: bool = False
    for call in calls:
        tool: RegisteredTool | None = registry.tools.get(call.name)
        parallel: bool = tool is not None and call_parallel(tool, call.arguments)
        if parallel and previous_parallel:
            groups[-1].append(call)
        else:
            groups.append([call])
        previous_parallel = parallel
    return groups


async def execute_calls(
    calls: Sequence[ToolCall],
    registry: ToolRegistry,
    hidden: Mapping[str, str],
    offered: Sequence[str],
    cut_last: bool,
    ctx: ToolContext,
    gate: RunGate,
    parallelism: int,
    ended: Callable[[ToolOutcome], None],
) -> list[ToolOutcome]:
    """Run the calls of one model turn in order, overlapping read-only ones. Results keep the call order; the text of
    each is clipped to the run's ``ctx.output_chars``. ``hidden`` maps the tools of the tool groups that are off to
    their group: a call of one of them runs as any call does, and its result says its group was off and is on now.
    ``ended`` is told each outcome as its call ends, so that a step cut part way still has the calls that had ended
    (item 159). A ``finish`` with calls after it does not end the run: it gets an error result, and the calls run
    (item 685)."""
    # A finish with calls after it is not taken: they were meant to run, and the run ends only on a finish that is last.
    # Known by the call itself, not its id, which a provider may leave empty or repeat.
    refused: dict[int, str] = {
        id(call): _finish_before_calls(calls[index + 1 :])
        for index, call in enumerate(calls[:-1])
        if call.name == FINISH_TOOL
    }
    if cut_last and calls:
        # The reply was cut at its limit (item 4098): the calls before the last that parse run, the last may be
        # half-written, so it does not run and the model is told to send it again whole.
        refused[id(calls[-1])] = (
            f"Your reply was cut off at its output limit, so this last call of {calls[-1].name} did not run: "
            "it may be half-written. Send it again whole if it is still needed."
        )
    slots: asyncio.Semaphore = asyncio.Semaphore(parallelism)

    async def one(call: ToolCall) -> ToolOutcome:
        outcome: ToolOutcome = await _execute_one(call, registry, hidden, offered, ctx, gate, refused.get(id(call)))
        ended(outcome)
        return outcome

    async def bounded(call: ToolCall) -> ToolOutcome:
        async with slots:
            return await one(call)

    outcomes: list[ToolOutcome] = []
    for group in _group_calls(calls, registry):
        _raise_if_cancelled()
        if len(group) == 1:
            outcomes.append(await one(group[0]))
        else:
            outcomes.extend(await _together([bounded(call) for call in group]))
    return outcomes


async def _together(calls: Sequence[Coroutine[object, object, ToolOutcome]]) -> list[ToolOutcome]:
    """Run ``calls`` at once and return their outcomes in their order. When one fails outside its tool (a stop of the
    run, an error no result tells) or the step is cancelled, the others are cancelled and awaited before the failure
    goes on, so no call of the group outlives it."""
    tasks: list[asyncio.Task[ToolOutcome]] = [asyncio.create_task(call) for call in calls]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
