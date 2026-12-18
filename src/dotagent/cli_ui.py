"""Terminal presentation of runs: progress lines, streamed text and interactive approval prompts."""

import asyncio
import os
import re
import select
import sys
import termios
import threading
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Literal, Protocol, TextIO

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from dotagent.agent.declined import CLI_DECIDER
from dotagent.agent.gate import YOLO_DECIDER
from dotagent.agent.held_secrets import SECRET_SEVERITY
from dotagent.agent.helpers import Unavailable, unavailable_text
from dotagent.agent.limits import LimitReached, RunLimits, limit_spent
from dotagent.agent.pages import page_address
from dotagent.agent.parking import PERMIT_DECIDER
from dotagent.agent.plan import StepStatus
from dotagent.agent.progress import Rung
from dotagent.agent.questions import QuestionOption, stored_options, takes_several, typed_answer
from dotagent.agent.resume import CallEnd, HandOff
from dotagent.config import ServerConfig
from dotagent.core.errors import PaymentNotProven, RunConflict
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.text import truncate_tail
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.runtime import Runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import ApprovalRecord, EventRecord, RunRecord

_STDIN_POLL_S: float = 0.2
_ARG_PREVIEW_CHARS: int = 140
_RESULT_PREVIEW_CHARS: int = 170
_PREFERRED_ARGS: tuple[str, ...] = ("command", "url", "path", "query", "goal", "text", "title", "name")
_CHILD_INDENT: str = "    │ "
# The answers that allow a step at ``allow? [y/N]``, and those that say a hand-off was done (item 558): Enter, as its
# prompt asks, or a yes; any other answer skips the hand-off rather than tell the run it happened.
_YES_WORDS: frozenset[str] = frozenset({"y", "yes", "e", "evet"})
_DONE_WORDS: frozenset[str] = frozenset({"", "done", *_YES_WORDS})


class Payload(BaseModel):
    """Event payloads as the terminal reads them; fields it does not render are ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore")


class RunStartedPayload(Payload):
    model: str
    parent_run_id: str | None = None


class AssistantPayload(Payload):
    step: int
    text: str
    tool_calls: list[str]
    input_tokens: int
    output_tokens: int


class DeltaPayload(Payload):
    kind: Literal["text", "thinking", "reset"]
    text: str
    step: int


class RunFinishedPayload(Payload):
    needs: str


class ToolCallPayload(Payload):
    call_id: str
    tool: str
    args: JsonObject


class ToolResultPayload(Payload):
    call_id: str
    tool: str
    ok: bool
    text: str
    images: list[str]
    seconds: float
    summary: str


class PolicyPayload(Payload):
    summary: str
    verdict: str
    reason: str


class PlanStepPayload(Payload):
    text: str
    status: StepStatus


class PlanPayload(Payload):
    steps: list[PlanStepPayload]
    # Plans stored before targets existed have none.
    targets: str = ""


class LimitPayload(Payload):
    """A run past its limit: what it had spent when that was seen, and its limits (0: none)."""

    seconds: float
    tokens: int
    max_minutes: float
    max_tokens: int


# What the terminal says when the owner types yes on a payment (item 2339): the proof is given elsewhere.
PAYMENT_ELSEWHERE: str = (
    "a payment is approved with your Face ID in Dot Next or a passkey in the web UI, never here: the card stays open "
    "there and the task waits for it"
)


class ApprovalPayload(Payload):
    approval_id: str
    tool: str
    summary: str
    severity: str
    args: JsonObject
    # When a step kept for the owner lapses (item 482); None for every other question.
    kept_until: float | None = None


class AutoApprovalPayload(Payload):
    """An approval that nobody was asked about: waived in yolo mode, or answered by the main model."""

    tool: str
    summary: str
    status: Literal["approved", "denied"]
    decided_by: str
    note: str


class GoalCheckPayload(Payload):
    decision: Literal["achieved", "improve", "continue", "blocked", "scheduled", "error"]
    reason: str
    check: int
    patience: int
    final: bool
    # Only the check of a run past its limit has it.
    limit: bool = False


class AnswerPathsPayload(Payload):
    """The paths a final answer named that do not exist: the run was sent back once to correct them."""

    missing: list[str]


class StallPayload(Payload):
    """A progress alert: what the watchdog saw (``detail``) and the rung it answered with (``action``), with the advice
    or the error of the main model for the consult rung. Events of the older stall guard carry only ``warnings``."""

    warnings: int
    action: Rung | None = None
    detail: str | None = None
    diagnosis: str | None = None
    next_steps: list[str] | None = None
    error: str | None = None


class NotePayload(Payload):
    text: str


class ModelSwitchedPayload(Payload):
    """A run that moved to a standby model because its own model could not answer."""

    previous: str = Field(alias="from")
    to: str
    reason: str


class HelperUnavailablePayload(Payload):
    """A helper model that could not answer a question of the run: why, and until when (seconds since the epoch) when
    it is paused."""

    model: str
    reason: str
    until: float | None


class JudgeUnavailablePayload(Payload):
    """The typed judge could not answer: why, until when (seconds since the epoch) nothing is asked of it, and the
    error."""

    reason: str
    until: float
    error: str


class EmbeddingFailedPayload(Payload):
    """The start of a run found its notes or its skills by their words alone: the embedding service failed (item
    256)."""

    purpose: Literal["notes", "skills"]
    error: str


class JudgeErrorPayload(Payload):
    """The service rejected a request of the judge or of judge_items, or answered outside its reference: an error of the
    code or the model, not an outage, so nothing is paused."""

    error: str


class TakeoverPayload(Payload):
    """The user took the browser over (the run waits at its next tool call); ``url`` is the tab they got."""

    source: str
    url: str | None


class HandbackPayload(Payload):
    source: str
    held_s: float


class ResumedCallPayload(Payload):
    tool: str
    end: CallEnd
    repeatable: bool


class ContinuedPayload(Payload):
    """The run's Claude Code program was cut off from outside and Dot started it again in the same run (item 1581): when
    it was cut, which continuation this is of how many, whether it is a new session, and how the program ended."""

    cut_at: str
    attempt: int
    of: int
    fresh_session: bool
    signal: str | None = None
    returncode: int | None = None
    said: str = ""


class ResumedPayload(Payload):
    """A run that goes on from where the run before it was cut off: that run, how it was cut off, whether the daemon
    resumed it on its own, and how each call of the step it was in ended."""

    from_run_id: str
    cut_off: HandOff
    automatic: bool
    calls: list[ResumedCallPayload]


class MemoriesPayload(Payload):
    ids: list[str]


class PageShownPayload(Payload):
    """A page the run showed in the conversation (``show_page``), which the daemon serves at an address of its own."""

    page_id: str
    title: str


class UiOptions(FrozenModel):
    interactive: bool
    stream_text: bool
    show_thinking: bool
    verbose: bool


def _set_aside_typed(fd: int) -> bool:
    """Discard what was typed at the terminal ``fd`` and not read yet: a line typed while a run worked (the next
    message of a chat) was meant for something else, and must not answer the prompt for a decision that comes after it
    (item 558). Whether a whole line was waiting. Standard input that is not a terminal (a pipe, a file) is kept: what
    it holds was given for the prompts ahead."""
    if not os.isatty(fd):
        return False
    waiting, _, _ = select.select([fd], [], [], 0)
    termios.tcflush(fd, termios.TCIFLUSH)
    return bool(waiting)


def _read_line_blocking(prompt: str, stop: threading.Event, fresh: bool) -> str | None:
    """Read one line from the terminal without ever blocking past ``stop`` (polls the raw descriptor). ``fresh``: only
    a line typed at the prompt answers it, what was typed before is set aside (:func:`_set_aside_typed`)."""
    fd: int = sys.stdin.fileno()
    if fresh and _set_aside_typed(fd):
        sys.stderr.write("    (what you typed before this question was set aside: answer it now)\n")
    sys.stderr.write(prompt)
    sys.stderr.flush()
    collected: bytearray = bytearray()
    while not stop.is_set():
        ready, _, _ = select.select([fd], [], [], _STDIN_POLL_S)
        if not ready:
            continue
        chunk: bytes = os.read(fd, 4096)
        if chunk == b"":
            return None
        newline: int = chunk.find(b"\n")
        if newline >= 0:
            collected.extend(chunk[:newline])
            return collected.decode("utf-8", errors="replace").rstrip("\r")
        collected.extend(chunk)
    return None


async def read_line(prompt: str, fresh: bool = False) -> str | None:
    """Prompt on stderr and read a line from stdin. ``None`` on end of input or when the task is cancelled. ``fresh``
    (the prompts for a decision): a line typed before the prompt appeared is set aside, not taken as the answer."""
    stop: threading.Event = threading.Event()
    try:
        return await asyncio.to_thread(_read_line_blocking, prompt, stop, fresh)
    finally:
        stop.set()


def print_result(run: RunRecord) -> None:
    """The answer of a run that ended on standard output, and its status, steps, tokens, id and thread on stderr."""
    sys.stdout.write(f"{run.result}\n")
    sys.stdout.flush()
    sys.stderr.write(
        f"[{run.status}] {run.steps} steps, {run.input_tokens} tokens in / {run.output_tokens} out, "
        f"run {run.id}, thread {run.thread_id}\n"
    )


class PromptReply(FrozenModel):
    """What ended the prompt for a decision: the line typed at it (``None`` at the end of input), or the decision that
    came first from elsewhere (the pages of the daemon) or from the deadline."""

    line: str | None
    decided: ApprovalRecord | None


_TERMINAL_CONTROL: re.Pattern[str] = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_BIDI_CONTROL: re.Pattern[str] = re.compile(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def _terminal_text(text: str) -> str:
    """Show terminal and direction controls literally, keeping tabs and normalizing CRLF line breaks."""
    shown: str = _TERMINAL_CONTROL.sub(lambda match: f"\\x{ord(match.group()):02x}", text.replace("\r\n", "\n"))
    return _BIDI_CONTROL.sub(lambda match: f"<U+{ord(match.group()):04X}>", shown)


def preview_args(args: JsonObject) -> str:
    """One line describing a tool call: the most telling argument first, then the others."""
    ordered: list[str] = [name for name in _PREFERRED_ARGS if name in args]
    ordered.extend(name for name in args if name not in ordered)
    parts: list[str] = []
    for name in ordered:
        value: JsonValue = args[name]
        rendered: str = value if isinstance(value, str) else dumps_compact(value)
        flat: str = " ".join(_terminal_text(rendered).split())
        parts.append(flat if name == ordered[0] else f"{name}={flat}")
    return truncate_tail(" ".join(parts), _ARG_PREVIEW_CHARS)


def first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return truncate_tail(line.strip(), _RESULT_PREVIEW_CHARS)
    return ""


class DecisionDesk(Protocol):
    """Where the terminal's decisions on a run's approvals go, and where it learns of one made without it: the broker
    of this process for a run it drives (:class:`RuntimeDesk`), the daemon's API for a run handed to the daemon
    (``dotagent.cli_handoff``)."""

    async def settled(self, approval_id: str) -> None:
        """Return once the approval ``approval_id`` was decided without the terminal (elsewhere, or by its deadline)."""
        ...

    async def record(self, approval_id: str) -> ApprovalRecord:
        """The stored approval ``approval_id``."""
        ...

    async def resolve(self, approval_id: str, approve: bool, note: str) -> None:
        """Store the terminal's decision, as :data:`CLI_DECIDER`; raises ``RunConflict`` when another came first."""
        ...


class RuntimeDesk:
    """The decisions of the terminal on the runs of this process: its approval broker and its store."""

    def __init__(self, runtime: Runtime) -> None:
        self._runtime: Runtime = runtime

    async def settled(self, approval_id: str) -> None:
        await self._runtime.approvals.settled(approval_id)

    async def record(self, approval_id: str) -> ApprovalRecord:
        return await self._runtime.store.get_approval(approval_id)

    async def resolve(self, approval_id: str, approve: bool, note: str) -> None:
        # A payment's yes needs the owner's own proof (item 2339), which the terminal cannot give: it is refused, and
        # the card stays open for Dot Next or the web UI.
        await self._runtime.approvals.resolve(approval_id, approve, CLI_DECIDER, note, None)


# One-line events: a pure function per kind returns the line to write; ``handle`` writes it (item 3379).
_PaintFn = Callable[[str, str], str]
_LineFn = Callable[[EventRecord, _PaintFn, ServerConfig, float], str]
_HandlerFn = Callable[["TerminalUi", EventRecord, bool], Awaitable[None] | None]


def _run_started_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    payload: RunStartedPayload = RunStartedPayload.model_validate(event.data)
    mark: str = "▶" if payload.parent_run_id is None else "↳"
    return paint(f"{mark} {event.run_id} · {payload.model}", "36")


def _tool_call_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    call: ToolCallPayload = ToolCallPayload.model_validate(event.data)
    return f"  {paint('›', '36')} {paint(call.tool, '1')} {preview_args(call.args)}"


def _policy_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    policy: PolicyPayload = PolicyPayload.model_validate(event.data)
    return paint(f"  ⚠ {policy.verdict}: {policy.summary} ({policy.reason})", "33")


def _answer_paths_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    missing: str = ", ".join(AnswerPathsPayload.model_validate(event.data).missing)
    return paint(f"  ◎ the answer names paths that do not exist, back to work: {missing}", "33")


def _memories_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    recalled: MemoriesPayload = MemoriesPayload.model_validate(event.data)
    noun: str = "note" if len(recalled.ids) == 1 else "notes"
    return paint(f"  ◆ {len(recalled.ids)} saved {noun} in context", "2")


def _page_shown_line(event: EventRecord, paint: _PaintFn, server: ServerConfig, _now: float) -> str:
    shown: PageShownPayload = PageShownPayload.model_validate(event.data)
    address: str = page_address(server.host, server.port, shown.page_id)
    return paint(f"  ▣ page “{shown.title}”: {address}", "36")


def _compacted_line(_event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    return paint("  ⇲ older context summarised", "2")


def _steer_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    return paint(f"  ✎ {NotePayload.model_validate(event.data).text}", "35")


def _continued_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    continued: ContinuedPayload = ContinuedPayload.model_validate(event.data)
    how: str = continued.signal or (
        f"exit code {continued.returncode}" if continued.returncode is not None else continued.said or "ended by Dot"
    )
    session: str = "in a new session" if continued.fresh_session else "in its session"
    return paint(
        f"  ↺ the program was cut off at {continued.cut_at} ({how}); Dot continued the run {session} "
        f"({continued.attempt} of {continued.of})",
        "33",
    )


def _model_switched_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    switched: ModelSwitchedPayload = ModelSwitchedPayload.model_validate(event.data)
    return paint(f"  ⇄ {switched.previous} cannot answer ({switched.reason}); on {switched.to} now", "33")


def _helper_unavailable_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, now: float) -> str:
    helper: HelperUnavailablePayload = HelperUnavailablePayload.model_validate(event.data)
    entry: Unavailable = Unavailable(model=helper.model, reason=helper.reason, until=helper.until)
    return paint(f"  ⚠ helper {unavailable_text(entry, now)} cannot answer", "33")


def _embedding_failed_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    lost: EmbeddingFailedPayload = EmbeddingFailedPayload.model_validate(event.data)
    found: str = "skills listed" if lost.purpose == "skills" else "notes recalled"
    return paint(f"  ⚠ {found} by their words alone: the embedding service failed ({lost.error})", "33")


def _judge_error_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    rejected: JudgeErrorPayload = JudgeErrorPayload.model_validate(event.data)
    return paint(f"  ⚠ The judge service rejected a request: {rejected.error}", "33")


def _takeover_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    taken: TakeoverPayload = TakeoverPayload.model_validate(event.data)
    where: str = "" if taken.url is None else f" at {taken.url}"
    return paint(f"  ✋ you took the browser over{where}; the run waits", "33")


def _handback_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, _now: float) -> str:
    back: HandbackPayload = HandbackPayload.model_validate(event.data)
    return paint(f"  ✋ you gave the browser back after {back.held_s:.0f} s; the run goes on", "33")


def _judge_unavailable_line(event: EventRecord, paint: _PaintFn, _server: ServerConfig, now: float) -> str:
    judge: JudgeUnavailablePayload = JudgeUnavailablePayload.model_validate(event.data)
    minutes: int = max(1, round((judge.until - now) / 60))
    return paint(
        f"  ⚠ the typed judge cannot answer ({judge.reason}) for {minutes} min; the patterns and the "
        "goal checker decide alone",
        "33",
    )


_LINE_EVENTS: dict[str, _LineFn] = {
    "run_started": _run_started_line,
    "tool_call": _tool_call_line,
    "policy": _policy_line,
    "answer_paths": _answer_paths_line,
    "memories": _memories_line,
    "page_shown": _page_shown_line,
    "compacted": _compacted_line,
    "steer": _steer_line,
    "claude_code_continued": _continued_line,
    "model_switched": _model_switched_line,
    "helper_unavailable": _helper_unavailable_line,
    "embedding_failed": _embedding_failed_line,
    "judge_error": _judge_error_line,
    "takeover": _takeover_line,
    "handback": _handback_line,
    "judge_unavailable": _judge_unavailable_line,
}
_STATEFUL_EVENTS: dict[str, _HandlerFn] = {
    "run_finished": lambda ui, e, delegated: ui._on_run_finished(e.data, delegated),
    "delta": lambda ui, e, delegated: None if delegated else ui._on_delta(DeltaPayload.model_validate(e.data)),
    "assistant": lambda ui, e, _d: ui._on_assistant(AssistantPayload.model_validate(e.data), e.run_id),
    "tool_result": lambda ui, e, _d: ui._on_tool_result(ToolResultPayload.model_validate(e.data)),
    "plan": lambda ui, e, _d: ui._on_plan(PlanPayload.model_validate(e.data)),
    "limit_reached": lambda ui, e, _d: ui._on_limit(LimitPayload.model_validate(e.data)),
    "approval_requested": lambda ui, e, _d: ui._on_approval(ApprovalPayload.model_validate(e.data)),
    "question_left": lambda ui, e, _d: ui._on_left_question(ApprovalPayload.model_validate(e.data)),
    "approval_auto": lambda ui, e, _d: ui._on_auto_approval(AutoApprovalPayload.model_validate(e.data)),
    "goal_check": lambda ui, e, _d: ui._on_goal_check(GoalCheckPayload.model_validate(e.data)),
    "stall": lambda ui, e, _d: ui._on_stall(StallPayload.model_validate(e.data)),
    "resumed": lambda ui, e, _d: ui._on_resumed(ResumedPayload.model_validate(e.data)),
}


class TerminalUi:
    """Writes run events to stderr and answers approval requests on the terminal, through ``desk``; ``server`` is the
    daemon's address, which the addresses of a run's pages name."""

    def __init__(self, desk: DecisionDesk, server: ServerConfig, options: UiOptions) -> None:
        self._desk: DecisionDesk = desk
        self._server: ServerConfig = server
        self._options: UiOptions = options
        self._out: TextIO = sys.stderr
        self._color: bool = self._out.isatty()
        self._open_line: bool = False
        self._pending_return: DeltaPayload | None = None
        self._streamed_steps: set[int] = set()
        self._streamed_text: str = ""
        self._delegated: set[str] = set()
        self._indent: str = ""
        # What the run said, as it ended, it needs from the user.
        self._needs: str = ""

    @property
    def needs_from_user(self) -> str:
        """What the run said, as it ended, it could not do without the user; empty when nothing."""
        return self._needs

    def _paint(self, text: str, code: str) -> str:
        shown: str = _terminal_text(text)
        return f"\x1b[{code}m{shown}\x1b[0m" if self._color else shown

    def _line(self, text: str) -> None:
        self._flush_return()
        if self._open_line:
            self._out.write("\n")
            self._open_line = False
        for part in text.split("\n"):
            self._out.write(self._indent + part + "\n")
        self._out.flush()

    def _inline(self, text: str) -> None:
        self._out.write(text)
        self._out.flush()
        self._open_line = not text.endswith("\n")

    def show_open_ends(self, needs: str, questions: Sequence[ApprovalRecord]) -> None:
        """Show what a run that ended needs from the user and the questions it left that are still open."""
        self._indent = ""
        if needs:
            self._line(self._paint(f"  ✋ what Dot needs from you: {needs}", "1;33"))
        for question in questions:
            said: str = "left for you" if question.kept_until is None else "kept for you"
            self._line(self._paint(f"  ? {said}: {question.summary}", "35"))
        if questions:
            self._line(
                self._paint(
                    "    answer in Dot Next, in the run's chat (or on the run's page in the web UI); "
                    "the answer carries the work on",
                    "2",
                )
            )

    def streamed(self, text: str) -> bool:
        """True when ``text`` is what was just streamed to the terminal (so the caller need not print it again)."""
        return self._streamed_text.strip() == text.strip() and text.strip() != ""

    async def handle(self, event: EventRecord) -> None:
        delegated: bool = event.run_id in self._delegated
        self._indent = _CHILD_INDENT if delegated else ""
        line: _LineFn | None = _LINE_EVENTS.get(event.kind)
        if line is not None:
            if event.kind == "run_started" and RunStartedPayload.model_validate(event.data).parent_run_id is not None:
                self._delegated.add(event.run_id)
                self._indent = _CHILD_INDENT
            self._line(line(event, self._paint, self._server, time.time()))
            return
        handler: _HandlerFn | None = _STATEFUL_EVENTS.get(event.kind)
        if handler is not None and (result := handler(self, event, delegated)) is not None:
            await result

    def _on_run_finished(self, data: JsonObject, delegated: bool) -> None:
        if not delegated:
            self._flush_return()
            self._needs = RunFinishedPayload.model_validate(data).needs.strip()

    def _on_delta(self, delta: DeltaPayload) -> None:
        if delta.kind == "reset":
            self._flush_return()
            if self._options.stream_text:
                self._line(self._paint("  … retrying the model call", "2"))
            self._streamed_text = ""
            return
        if delta.kind == "thinking":
            if self._options.show_thinking:
                self._stream_delta(delta)
            return
        if self._options.stream_text:
            if delta.step not in self._streamed_steps:
                self._streamed_steps.add(delta.step)
                self._streamed_text = ""
            self._streamed_text += delta.text
            self._stream_delta(delta)

    def _write_delta(self, delta: DeltaPayload, text: str) -> None:
        self._inline(self._paint(text, "2") if delta.kind == "thinking" else _terminal_text(text))

    def _flush_return(self) -> None:
        if self._pending_return is not None:
            self._write_delta(self._pending_return, "\r")
            self._pending_return = None

    def _stream_delta(self, delta: DeltaPayload) -> None:
        """Hold a trailing carriage return until the next chunk tells whether it belongs to a CRLF."""
        text: str = delta.text
        pending: DeltaPayload | None = self._pending_return
        if pending is not None:
            if pending.kind == delta.kind and pending.step == delta.step:
                text = "\r" + text
                self._pending_return = None
            else:
                self._flush_return()
        if text.endswith("\r"):
            self._pending_return = delta
            text = text[:-1]
        if text:
            self._write_delta(delta, text)

    def _on_assistant(self, assistant: AssistantPayload, run_id: str) -> None:
        self._flush_return()
        if self._open_line:
            self._out.write("\n")
            self._open_line = False
        streamed: bool = run_id not in self._delegated and assistant.step in self._streamed_steps
        if assistant.text.strip() and not streamed:
            self._line(_terminal_text(assistant.text).strip())
        if self._options.verbose:
            self._line(
                self._paint(
                    f"  · step {assistant.step}: {assistant.input_tokens} in / {assistant.output_tokens} out tokens",
                    "2",
                )
            )

    def _on_tool_result(self, result: ToolResultPayload) -> None:
        mark: str = self._paint("✓", "32") if result.ok else self._paint("✗", "31")
        shown: str = first_line(_terminal_text(result.text))
        images: str = f" [{len(result.images)} image]" if result.images else ""
        detail: str = f"  {shown}" if shown else ""
        self._line(f"  {mark} {self._paint(f'{result.seconds:.1f}s', '2')}{images}{detail}")
        if self._options.verbose:
            for extra in result.text.splitlines()[1:12]:
                self._line(self._paint(f"      {truncate_tail(extra, _RESULT_PREVIEW_CHARS)}", "2"))

    def _on_plan(self, plan: PlanPayload) -> None:
        marks: dict[StepStatus, str] = {"pending": "○", "in_progress": "◐", "done": "●", "failed": "✕", "skipped": "–"}
        self._line(self._paint("  plan", "1"))
        if plan.targets:
            self._line(self._paint(f"    ◎ {plan.targets}", "1"))
        for step in plan.steps:
            self._line(f"    {marks[step.status]} {_terminal_text(step.text)}")

    def _on_limit(self, limit: LimitPayload) -> None:
        reached: LimitReached = LimitReached(
            seconds=limit.seconds,
            tokens=limit.tokens,
            limits=RunLimits(max_minutes=limit.max_minutes, max_tokens=limit.max_tokens),
        )
        self._line(self._paint(f"  ⏱ limit reached ({limit_spent(reached)}): told to finish now", "33"))

    def _on_resumed(self, resumed: ResumedPayload) -> None:
        who: str = "on its own when the daemon started" if resumed.automatic else "by hand"
        before: str = resumed.from_run_id
        hows: dict[HandOff, str] = {
            "daemon_restarted": f"the daemon stopped while run {before} worked",
            "daemon_shutdown": f"the daemon was shut down while run {before} worked",
            "process_ended": f"the dotx command that drove run {before} was told to end while it worked",
            "process_died": f"the dotx command that drove run {before} died while it worked",
            "blocked": f"run {before} was blocked",
            "failed": f"run {before} failed",
            "unverified": f"run {before} ended not verified",
            "partial": f"run {before} ended partly done",
            "unaccepted": f"the goal check did not accept the end of run {before}",
            "stopped": f"you stopped run {before}",
            "continued": f"you said to continue run {before}",
        }
        self._line(self._paint(f"  ↺ resumed {who}: {hows[resumed.cut_off]}", "35"))
        ends: dict[CallEnd, str] = {
            "succeeded": "finished",
            "failed": "failed",
            "cut_off": "cut off",
            "not_started": "not started",
        }
        for call in resumed.calls:
            risk: str = " (it may have changed something)" if call.end == "cut_off" and not call.repeatable else ""
            self._line(self._paint(f"    {call.tool}: {ends[call.end]}{risk}", "2"))

    def _on_auto_approval(self, decided: AutoApprovalPayload) -> None:
        if decided.decided_by == YOLO_DECIDER:
            self._line(self._paint(f"  ⚡ yolo: {decided.summary}", "33"))
            return
        if decided.decided_by == PERMIT_DECIDER:
            # A step the owner allowed when it was kept for them (item 483).
            self._line(self._paint(f"  ✓ allowed by you earlier: {decided.summary}", "32"))
            return
        verdict: str = "approved" if decided.status == "approved" else "denied"
        code: str = "32" if decided.status == "approved" else "31"
        reason: str = f" — {decided.note}" if decided.note else ""
        self._line(self._paint(f"  ⚖ {decided.decided_by} {verdict}: {decided.summary}{reason}", code))

    def _on_stall(self, stall: StallPayload) -> None:
        if stall.action is None or stall.detail is None:
            self._line(self._paint("  ↻ repeating itself; nudged to change approach", "33"))
            return
        answers: dict[Rung, str] = {
            "nudge": "nudged to change approach",
            "replan": "next step may only plan or finish",
            "consult": "second opinion from the review model",
            "ask": "next step may only ask you or finish",
            "stop": "stopped",
        }
        ends: bool = stall.action == "stop" or stall.error is not None
        self._line(
            self._paint(f"  ↻ not getting anywhere: {stall.detail} → {answers[stall.action]}", "31" if ends else "33")
        )
        if stall.error is not None:
            self._line(self._paint(f"    the review model could not answer, so the run stops: {stall.error}", "31"))
        if stall.diagnosis is not None:
            self._line(self._paint(f"    {stall.diagnosis}", "2"))
        for step in stall.next_steps or []:
            self._line(self._paint(f"    → {step}", "2"))

    def _on_goal_check(self, check: GoalCheckPayload) -> None:
        reason: str = f" — {check.reason}" if check.reason else ""
        match check.decision:
            case "achieved":
                self._line(self._paint(f"  ◎ goal check: reached{reason}", "32"))
            case "improve" if check.final:
                self._line(self._paint(f"  ◎ goal check: reached{reason}", "32"))
            case "improve":
                self._line(
                    self._paint(
                        f"  ◎ goal check {check.check}/{check.patience}: reached, making it better{reason}", "32"
                    )
                )
            case "continue" if check.limit:
                self._line(self._paint(f"  ◎ goal check: not reached at the limit{reason}", "31"))
            case "continue":
                note: str = "back to work" if not check.final else "gave up"
                self._line(self._paint(f"  ◎ goal check {check.check}/{check.patience}: not yet, {note}{reason}", "33"))
            case "blocked":
                self._line(self._paint(f"  ◎ goal check: blocked{reason}", "31"))
            case "scheduled":
                self._line(self._paint(f"  ◎ goal check: the rest waits on a scheduled run{reason}", "32"))
            case "error":
                self._line(self._paint(f"  ◎ goal check could not run{reason}", "31"))

    async def _on_approval(self, request: ApprovalPayload) -> None:
        if request.severity == "question":
            await self._ask_question(request)
            return
        await self._ask_approval(request)

    def _show_options(self, options: tuple[QuestionOption, ...], several: bool) -> None:
        """The options of a question, numbered, each with what it leads to and whether the run recommends it."""
        for number, option in enumerate(options, 1):
            recommended: str = " (recommended)" if option.recommended else ""
            description: str = f" — {option.description}" if option.description else ""
            self._line(self._paint(f"    {number}. {option.label}{recommended}{description}", "2"))
        if options:
            numbers: str = "numbers separated by commas" if several else "a number"
            self._line(self._paint(f"    answer with {numbers}, or in your own words", "2"))

    def _on_left_question(self, question: ApprovalPayload) -> None:
        if question.kept_until is not None:
            self._line(self._paint(f"  ✋ {question.summary}", "1;35"))
            self._line(self._paint("    kept for you: nobody answered in time, and the run goes on without it", "2"))
            return
        self._line(self._paint(f"  ? {question.summary}", "1;35"))
        self._show_options(stored_options(question.args), takes_several(question.args))
        self._line(self._paint("    left for you: the run goes on without the answer", "2"))

    async def _ask_question(self, request: ApprovalPayload) -> None:
        options: tuple[QuestionOption, ...] = stored_options(request.args)
        several: bool = takes_several(request.args)
        self._line(self._paint(f"  ? {request.summary}", "1;35"))
        self._show_options(options, several)
        if not self._options.interactive:
            await self._resolve(request, approve=False, note="no answer was given")
            return
        reply: PromptReply = await self._read_unless_decided(request.approval_id, "  answer> ")
        if reply.decided is not None:
            self._say_decided(reply.decided)
            return
        if reply.line is None or not reply.line.strip():
            await self._resolve(request, approve=False, note="no answer was given")
            return
        await self._resolve(request, approve=True, note=typed_answer(options, several, reply.line))

    async def _ask_approval(self, request: ApprovalPayload) -> None:
        handoff: bool = request.severity == "handoff"
        label: str = "hand-off" if handoff else f"approval ({request.severity})"
        self._line(self._paint(f"  ⚠ {label}: {request.summary}", "1;33"))
        if not self._options.interactive:
            self._line(self._paint("    no interactive terminal: denied", "2"))
            await self._resolve(request, approve=False, note="no interactive terminal was available")
            return
        if request.severity == SECRET_SEVERITY:
            # A secret is given on the card of Dot's page alone (item 857): typed here it would stand in the terminal,
            # and a yes with no value would tell the run it was given.
            asked: PromptReply = await self._read_unless_decided(
                request.approval_id, "    give it on the card of Dot's page; press Enter to decline> "
            )
            if asked.decided is not None:
                self._say_decided(asked.decided)
                return
            await self._resolve(request, approve=False, note="")
            return
        prompt: str = (
            "    do this step yourself, then press Enter (any other answer skips it)> "
            if handoff
            else "    allow? [y/N]> "
        )
        reply: PromptReply = await self._read_unless_decided(request.approval_id, prompt)
        if reply.decided is not None:
            self._say_decided(reply.decided)
            return
        answer: str | None = None if reply.line is None else reply.line.strip().lower()
        if handoff:
            done: bool = answer is not None and answer in _DONE_WORDS
            note: str = (
                "the user completed the step themselves" if done else "the user skipped the step in the terminal"
            )
            await self._resolve(request, approve=done, note=note)
            return
        approved: bool = answer is not None and answer in _YES_WORDS
        await self._resolve(request, approve=approved, note="" if approved else "denied in the terminal")

    async def _read_unless_decided(self, approval_id: str, prompt: str) -> PromptReply:
        """The line typed at ``prompt`` for the approval ``approval_id``, unless the approval is decided first without
        it: on the pages of the daemon, whose decisions reach the runs of this command, or by the deadline."""
        reading: asyncio.Task[str | None] = asyncio.create_task(read_line(prompt, fresh=True))
        settling: asyncio.Task[None] = asyncio.create_task(self._desk.settled(approval_id))
        try:
            done, _ = await asyncio.wait({reading, settling}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            reading.cancel()
            settling.cancel()
            await asyncio.wait({reading, settling})
        line: str | None = None if settling in done else reading.result()
        # Without a line typed (a decision from elsewhere, the end of input) the prompt's line is still open: what
        # follows starts on a line of its own.
        self._open_line = line is None
        if settling in done:
            return PromptReply(line=None, decided=await self._desk.record(approval_id))
        return PromptReply(line=line, decided=None)

    def _say_decided(self, decided: ApprovalRecord) -> None:
        """Say how an approval was decided without the prompt: elsewhere, or by the deadline (its note says so once it
        is stored)."""
        if decided.status not in ("approved", "denied"):
            self._line(self._paint(f"    {decided.note or 'the wait for an answer is over'}", "2"))
            return
        approved: bool = decided.status == "approved"
        verdict: str = ("answered" if approved else "skipped") if decided.severity == "question" else decided.status
        where: str = "on the pages" if decided.decided_by == UI_SOURCE else f"by {decided.decided_by}"
        note: str = f": {decided.note}" if decided.note else ""
        self._line(self._paint(f"    {verdict} {where}{note}", "32" if approved else "31"))

    async def _resolve(self, request: ApprovalPayload, approve: bool, note: str) -> None:
        """Store the decision made at this terminal, unless one made elsewhere came first: the run goes on with that
        one, which is said instead."""
        try:
            await self._desk.resolve(request.approval_id, approve, note)
        except RunConflict:
            self._say_decided(await self._desk.record(request.approval_id))
        except PaymentNotProven:
            # A payment's yes needs the owner's own proof (item 2339), which no terminal gives: the card stays open
            # where it can be given, and the run keeps waiting for it.
            self._line(self._paint(f"    {PAYMENT_ELSEWHERE}", "33"))
