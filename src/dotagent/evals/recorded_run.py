"""A run's stored events read as a trace (item 2584): what the record proves of each span, and why a span it cannot
replay is not replayable.

The events a run wrote are the only source: its replies (``assistant``), its calls and their results (``tool_call`` and
``tool_result``, paired by ``call_id``), the reminder of its open acts (``evidence_reminder``), the owner's words and
answers, the main model's verdicts, its compactions and its end. Nothing is read from a runtime, a tool or a model,
and no recorded answer authorizes anything: an approval on record is fixture data, never a yes to a real step.

What the trace keeps, per call: its id, tool, masked arguments (each string cut in the middle past 4,000 chars), the
call it was made in (``parent_call_id``, a ``code_run``'s), the step of the reply that asked for it, and its result: ok,
refused, steered, the text the model was shown (masked, cut in the middle past 4,000 chars), the action the gate weighed
(kind, risk, target, summary, flags), whether the gate decided it, the tally of an act's steps and the taint after it.

What the trace does not keep, so that no replay may assume it: a write's read-back (``ToolResult.read_back``,
``unheld_write``, item 2568), the text past an event's cut, a script or a command past its cut or behind a mask, the
compaction's summary, the prompt, and the program's own control flow on the owner's Claude plan.

The three ways a run works are read as their events show them:

- **Dot's loop**: a reply's event comes first and the calls of its step follow it; the calls of a step are the calls the
  reply names (checked: a step whose calls differ is ambiguous). Calls before the first reply are Dot's own reads of
  skills, step 0.
- **Claude Code** (``claude_code:``): the program asks Dot's tools over the bridge, which runs them through Dot's own
  executor, so its calls and results are written as Dot's are; the reply's event is written after the calls of its step,
  and calls that overlap two replies cannot be placed in a step (``step`` is ``None``: not ambiguous, since the end of
  such a run reads its calls in the order they ended, not by step).
- **OpenCode** (``opencode:``, Zen's free models): its own tools (``opencode_*``) run in OpenCode, not in Dot's
  executor; their spans are not replayable. ``opencode_go:`` is a provider of Dot's loop, not this harness.

Pure: events come in, a :class:`RecordedRun` goes out.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import JsonValue, ValidationError

from dotagent.agent.verify import OpenAct
from dotagent.core.outcomes import StepTally
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.types import split_model_ref
from dotagent.policy.types import ActionInfo
from dotagent.store.models import EventRecord

type Harness = Literal["dot", "claude_code", "opencode"]

type SpanKind = Literal[
    "step", "call", "steer", "approval", "question", "compaction", "goal_check", "stall", "reminder"
]

# Why a span is not replayable. The first five make the trace ambiguous: it cannot say what happened, so it is not
# recovered and no decision is replayed from it. The others are spans the trace tells but a replay does not serve.
type SpanReason = Literal[
    "repeated_call_id",
    "result_without_call",
    "nested_without_parent",
    "calls_unlike_reply",
    "unreadable",
    "opencode_native",
    "stranded",
    "owner_input",
    "fixture_only",
    "summary_not_kept",
    "model_verdict",
]

AMBIGUOUS: frozenset[SpanReason] = frozenset(
    {"repeated_call_id", "result_without_call", "nested_without_parent", "calls_unlike_reply", "unreadable"}
)

REASON_WORDS: dict[SpanReason, str] = {
    "repeated_call_id": "the call id occurs more than once, so its result cannot be told apart",
    "result_without_call": "a result whose call is not on record",
    "nested_without_parent": "a call made inside another call that is not on record",
    "calls_unlike_reply": "the calls after a reply are not the calls the reply named",
    "unreadable": "the recorded action or open act does not fit today's model of one",
    "opencode_native": "a tool of OpenCode's own: it ran in OpenCode, not in Dot's executor",
    "stranded": "the call has no result on record: the run was stopped while it ran",
    "owner_input": "the owner's words into the run: no replay places them yet",
    "fixture_only": "a recorded answer to a question or an approval: fixture data, it authorizes nothing",
    "summary_not_kept": "a compaction: its summary is not kept",
    "model_verdict": "the review model's verdict: today's code cannot decide it again without a model",
}

# The prefix of OpenCode's own tools as Dot records them (``dotagent.opencode.run.TOOL_PREFIX``, held equal by a test).
OPENCODE_TOOL_PREFIX: str = "opencode_"
# The mark ``truncate_middle`` puts where it cut a text (``core.text._omitted_mark``).
_CUT_MARK: re.Pattern[str] = re.compile(r"\n\.\.\.\[\d+ chars omitted\]\.\.\.\n")
# The step of the calls Dot's loop makes before the model's first reply (``loop._read_same_goal_skills``: the skills of
# runs with the same goal, read for it): no reply asked for them, and the run's facts do not fold them.
DOTS_OWN_STEP: int = 0
# The tools whose action keeps the script it runs whole (``ActionInfo.body``) while its event keeps only the arguments.
_SCRIPT_TOOLS: frozenset[str] = frozenset({"browser_eval", "safari_eval"})

_SPAN_OF_KIND: dict[str, tuple[SpanKind, SpanReason]] = {
    "steer": ("steer", "owner_input"),
    "approval_decided": ("approval", "fixture_only"),
    "approval_auto": ("approval", "fixture_only"),
    "approval_requested": ("approval", "fixture_only"),
    "question_left": ("question", "fixture_only"),
    "compacted": ("compaction", "summary_not_kept"),
    "goal_check": ("goal_check", "model_verdict"),
    "stall": ("stall", "model_verdict"),
}

# The kinds of events the parser reads; the store reads no other.
READ_KINDS: tuple[str, ...] = (
    "assistant",
    "tool_call",
    "tool_result",
    "evidence_reminder",
    "run_finished",
    *_SPAN_OF_KIND,
)


class RunHeader(FrozenModel):
    """The run as its row holds it: ``ending`` is its end reason as :func:`dotagent.store.endings.classify_ending`
    reads it (``active`` for one that has not ended)."""

    id: str
    model: str
    mode: str
    status: str
    ending: str
    source: str
    parent_run_id: str | None


class RecordedResult(FrozenModel):
    """A call's result as its event holds it. ``handed_off`` is a step the owner did themselves: a result that is ok,
    whose action the gate weighed but did not decide (the gate raised :class:`dotagent.core.errors.HandedOff`).
    ``text_cut`` says the event cut the text the model was shown. ``action`` is ``None`` for a call that never
    reached its tool's classification (an unknown tool, arguments that did not fit) and for OpenCode's tools that did
    not ask."""

    event_id: int
    ok: bool
    refused: bool
    steered: bool
    handed_off: bool
    text: str
    text_cut: bool
    tally: StepTally | None
    action: ActionInfo | None
    tainted: bool | None


class RecordedCall(FrozenModel):
    """A call as its events hold it: ``step`` is the step of the reply that asked for it (``None`` where the trace
    cannot place it), ``parent_call_id`` the call it was made in, ``native`` one of OpenCode's own tools,
    ``cut_arguments`` the names of its arguments whose string the event cut or masked, and ``result`` ``None`` for a
    call with none on record."""

    call_id: str
    tool: str
    event_id: int
    arguments: JsonObject
    cut_arguments: tuple[str, ...]
    parent_call_id: str | None
    step: int | None
    native: bool
    result: RecordedResult | None


class RecordedStep(FrozenModel):
    """A reply of the model: its step and the names of the calls it asked for, in its order."""

    number: int
    event_id: int
    tools: tuple[str, ...]


class RecordedReminder(FrozenModel):
    """The run sent back for its open acts (item 2096), with the acts the loop held open then."""

    event_id: int
    open_acts: tuple[OpenAct, ...]


class Span(FrozenModel):
    """A part of the trace: ``reason`` is ``None`` when a replay can serve it, else why it cannot."""

    event_id: int
    kind: SpanKind
    label: str
    reason: SpanReason | None


class RecordedRun(FrozenModel):
    """A run's trace: its steps, calls (in the order of their call events), reminders and spans; ``finished`` says its
    end is on record."""

    header: RunHeader
    harness: Harness
    steps: tuple[RecordedStep, ...]
    calls: tuple[RecordedCall, ...]
    reminders: tuple[RecordedReminder, ...]
    spans: tuple[Span, ...]
    finished: bool


def harness_of(model: str) -> Harness:
    """How a run on ``model`` worked (``agent.manager.run_way``): in Claude Code, in OpenCode, or in Dot's loop."""
    split: tuple[str, str] | None = split_model_ref(model)
    provider: str = split[0] if split is not None else ""
    if provider == "claude_code":
        return "claude_code"
    if provider == "opencode":
        return "opencode"
    return "dot"


def trace_recovered(run: RecordedRun) -> bool:
    """Whether the trace is recovered: its end is on record and no span of it is ambiguous."""
    return run.finished and not any(span.reason in AMBIGUOUS for span in run.spans)


def unreplayable(run: RecordedRun) -> tuple[Span, ...]:
    """The spans of ``run`` a replay cannot serve, in the order of their events."""
    return tuple(span for span in run.spans if span.reason is not None)


def is_cut(text: str) -> bool:
    """Whether ``text`` carries the mark of a cut in its middle."""
    return _CUT_MARK.search(text) is not None


@dataclass
class _Call:
    """A call while its events are read."""

    call_id: str
    tool: str
    event_id: int
    arguments: JsonObject
    parent_call_id: str | None
    step: int | None
    native: bool
    reason: SpanReason | None = None
    result: RecordedResult | None = None


@dataclass
class _Reading:
    """What has been read of a run's events so far."""

    harness: Harness
    calls: list[_Call] = field(default_factory=list)
    steps: list[RecordedStep] = field(default_factory=list)
    reminders: list[RecordedReminder] = field(default_factory=list)
    others: list[Span] = field(default_factory=list)
    # The top-level calls since the newest reply (Dot's loop) or waiting for theirs (the harnesses).
    pending: list[_Call] = field(default_factory=list)
    finished: bool = False


def _text(data: JsonObject, key: str) -> str:
    value: JsonValue = data.get(key)
    return value if isinstance(value, str) else ""


def _flag(data: JsonObject, key: str) -> bool:
    return data.get(key) is True


def _names(data: JsonObject) -> tuple[str, ...]:
    value: JsonValue = data.get("tool_calls")
    return tuple(name for name in value if isinstance(name, str)) if isinstance(value, list) else ()


def _cut_arguments(arguments: JsonObject) -> tuple[str, ...]:
    """The arguments whose string the event cut or masked: a replay cannot read what they held."""
    return tuple(
        sorted(
            name for name, value in arguments.items() if isinstance(value, str) and (is_cut(value) or "***" in value)
        )
    )


def _action(call: _Call, data: JsonObject) -> ActionInfo | None:
    """The action the gate weighed, as the result's event holds it; the script of ``browser_eval`` from the call's
    arguments, where the action keeps it whole. Raises :class:`pydantic.ValidationError` for one that does not fit."""
    kind: str = _text(data, "kind")
    if kind == "":
        return None
    flags: JsonValue = data.get("flags")
    script: JsonValue = call.arguments.get("script")
    return ActionInfo.model_validate(
        {
            "tool": call.tool,
            "kind": kind,
            "risk": _text(data, "risk"),
            "summary": _text(data, "summary"),
            "target": _text(data, "target"),
            "flags": [flag for flag in flags if isinstance(flag, str)] if isinstance(flags, list) else [],
            "body": script if call.tool in _SCRIPT_TOOLS and isinstance(script, str) else "",
        }
    )


def _result(call: _Call, event: EventRecord) -> RecordedResult:
    """A call's result. Raises :class:`pydantic.ValidationError` for an action or a tally that does not fit."""
    data: JsonObject = event.data
    action: ActionInfo | None = _action(call, data)
    tally: JsonValue = data.get("tally")
    ok: bool = _flag(data, "ok")
    tainted: JsonValue = data.get("tainted")
    return RecordedResult(
        event_id=event.id,
        ok=ok,
        refused=_flag(data, "refused"),
        steered=_flag(data, "steered"),
        handed_off=ok and action is not None and data.get("decision") is None and not call.native,
        text=_text(data, "text"),
        text_cut=is_cut(_text(data, "text")),
        tally=None if not isinstance(tally, dict) else StepTally.model_validate(tally),
        action=action,
        tainted=tainted if isinstance(tainted, bool) else None,
    )


def _close_step(reading: _Reading, step: RecordedStep | None) -> None:
    """In Dot's loop, the calls read since a reply are that reply's: they are its step when their names are the reply's
    names, else ambiguous. Calls read before the first reply are Dot's own (:data:`DOTS_OWN_STEP`)."""
    if step is None:
        reading.pending = []
        return
    if Counter(call.tool for call in reading.pending) != Counter(step.tools):
        for call in reading.pending:
            call.reason = call.reason or "calls_unlike_reply"
    reading.pending = []


def _place_in_step(reading: _Reading, step: RecordedStep) -> None:
    """On a harness, the calls read before a reply are its step when their names are the reply's; otherwise none of
    them can be placed (``step`` stays ``None``)."""
    if Counter(call.tool for call in reading.pending) == Counter(step.tools):
        for call in reading.pending:
            call.step = step.number
    reading.pending = []


def _read_call(reading: _Reading, event: EventRecord) -> None:
    data: JsonObject = event.data
    call_id: str = _text(data, "call_id")
    parent: str = _text(data, "parent_call_id")
    arguments: JsonValue = data.get("args")
    tool: str = _text(data, "tool")
    native: bool = reading.harness == "opencode" and tool.startswith(OPENCODE_TOOL_PREFIX)
    parent_call: _Call | None = next((call for call in reading.calls if call.call_id == parent), None)
    newest_step: int | None = None
    if reading.harness == "dot":
        newest_step = reading.steps[-1].number if reading.steps else DOTS_OWN_STEP
    call: _Call = _Call(
        call_id=call_id,
        tool=tool,
        event_id=event.id,
        arguments=arguments if isinstance(arguments, dict) else {},
        parent_call_id=parent or None,
        step=(parent_call.step if parent_call is not None else None) if parent else newest_step,
        native=native,
    )
    if any(other.call_id == call_id for other in reading.calls) or call_id == "":
        call.reason = "repeated_call_id"
        for other in reading.calls:
            if other.call_id == call_id:
                other.reason = "repeated_call_id"
    elif parent and parent_call is None:
        call.reason = "nested_without_parent"
    elif native:
        call.reason = "opencode_native"
    reading.calls.append(call)
    if not parent:
        reading.pending.append(call)


def _read_result(reading: _Reading, event: EventRecord) -> None:
    call_id: str = _text(event.data, "call_id")
    owners: list[_Call] = [call for call in reading.calls if call.call_id == call_id]
    if not owners:
        reading.others.append(
            Span(
                event_id=event.id,
                kind="call",
                label=f"result of {_text(event.data, 'tool')}",
                reason="result_without_call",
            )
        )
        return
    call: _Call = owners[-1]
    if call.result is not None:
        call.reason = "repeated_call_id"
        return
    try:
        call.result = _result(call, event)
    except ValidationError:
        call.reason = call.reason or "unreadable"


def _read_reminder(reading: _Reading, event: EventRecord) -> None:
    acts: JsonValue = event.data.get("open_acts")
    try:
        kept: tuple[OpenAct, ...] = tuple(
            OpenAct.model_validate(act) for act in (acts if isinstance(acts, list) else [])
        )
    except ValidationError:
        reading.others.append(Span(event_id=event.id, kind="reminder", label="open acts", reason="unreadable"))
        return
    reading.reminders.append(RecordedReminder(event_id=event.id, open_acts=kept))
    reading.others.append(Span(event_id=event.id, kind="reminder", label=f"{len(kept)} open acts", reason=None))


def _read_reply(reading: _Reading, event: EventRecord) -> None:
    number: JsonValue = event.data.get("step")
    step: RecordedStep = RecordedStep(
        number=number if isinstance(number, int) else 0, event_id=event.id, tools=_names(event.data)
    )
    if reading.harness == "dot":
        _close_step(reading, reading.steps[-1] if reading.steps else None)
    else:
        _place_in_step(reading, step)
    reading.steps.append(step)


def _read(reading: _Reading, event: EventRecord) -> None:
    match event.kind:
        case "assistant":
            _read_reply(reading, event)
        case "tool_call":
            _read_call(reading, event)
        case "tool_result":
            _read_result(reading, event)
        case "evidence_reminder":
            _read_reminder(reading, event)
        case "run_finished":
            reading.finished = True
        case kind if kind in _SPAN_OF_KIND:
            span_kind, reason = _SPAN_OF_KIND[kind]
            reading.others.append(Span(event_id=event.id, kind=span_kind, label=kind, reason=reason))
        case _:
            return


def _frozen(call: _Call) -> RecordedCall:
    return RecordedCall(
        call_id=call.call_id,
        tool=call.tool,
        event_id=call.event_id,
        arguments=call.arguments,
        cut_arguments=_cut_arguments(call.arguments),
        parent_call_id=call.parent_call_id,
        step=call.step,
        native=call.native,
        result=call.result,
    )


def _call_span(call: _Call) -> Span:
    reason: SpanReason | None = call.reason or (None if call.result is not None else "stranded")
    return Span(event_id=call.event_id, kind="call", label=f"{call.tool} ({call.call_id})", reason=reason)


def parse_run(header: RunHeader, events: Sequence[EventRecord]) -> RecordedRun:
    """The trace of the run ``header`` names from its ``events`` (any order; read by id). Events of other runs and of
    kinds the trace does not read are left out."""
    reading: _Reading = _Reading(harness=harness_of(header.model))
    for event in sorted(events, key=lambda event: event.id):
        if event.run_id == header.id:
            _read(reading, event)
    if reading.harness == "dot":
        _close_step(reading, reading.steps[-1] if reading.steps else None)
    step_spans: list[Span] = [
        Span(event_id=step.event_id, kind="step", label=f"step {step.number}", reason=None) for step in reading.steps
    ]
    spans: list[Span] = sorted(
        [*step_spans, *(_call_span(call) for call in reading.calls), *reading.others], key=lambda span: span.event_id
    )
    return RecordedRun(
        header=header,
        harness=reading.harness,
        steps=tuple(reading.steps),
        calls=tuple(_frozen(call) for call in reading.calls),
        reminders=tuple(reading.reminders),
        spans=tuple(spans),
        finished=reading.finished,
    )
