"""The evidence end of a recorded run decided again by today's code (item 2585), with no model, tool or runtime.

A run that finishes with success while acts of it are open (a file written and never read back, a page clicked and
never read, the screen typed into and never looked at) is sent back once, then ends not verified (item 2096,
:func:`dotagent.agent.loop.evidence_end`). 21 of the owner's top-level runs ended so in the week to 2026-12-03. This
module folds the calls of a :class:`RecordedRun` through today's :func:`dotagent.agent.verify.with_outcomes`, in the
order the run's own loop folded them, and asks today's :func:`evidence_end` and
:func:`dotagent.store.endings.classify_ending` what the end was: the failure predicate is that ending, ``unverified``,
produced by the current decision code alone, never copied from the record.

The order is the loop's: in Dot's loop, a step's calls in the order of its reply, each followed by the calls made inside
it (``with_nested``), and none of the skills it read before the first reply; on the Claude plan, each call of Dot's
tool as it ended, with no call made inside another (``_Record.called``). OpenCode's runs have no evidence end and chats
none either.

The record does not keep everything the fold reads, so the fold runs twice, at the two edges of what the record allows:

- ``fewest`` open acts: every write read itself back (``read_back``, item 2568), no failed write left its file
  changed (``unheld_write``), a command whose result was cut or whose line was masked showed the lines of every file
  the run wrote, and a script in the page that the event cut or masked only read it;
- ``most`` open acts: no write read itself back, every failed write left its file changed, a cut result showed only
  what the event kept, and a cut or masked script acted.

A verdict both edges give is what today's code decides on that record; edges that differ leave it ``undetermined``,
with what the record lacked. Pure.
"""

import os
from collections.abc import Sequence
from typing import Literal

from pydantic import JsonValue

from dotagent.agent.executor import ToolOutcome
from dotagent.agent.loop import RunOutcome, SendBack, evidence_end
from dotagent.agent.verify import OpenAct, RunFacts, new_facts, with_outcomes
from dotagent.core.types import FrozenModel
from dotagent.evals.recorded_run import (
    DOTS_OWN_STEP,
    RecordedCall,
    RecordedReminder,
    RecordedResult,
    RecordedRun,
    RecordedStep,
    trace_recovered,
)
from dotagent.llm.types import ToolCall
from dotagent.policy.types import ActionInfo
from dotagent.store.endings import classify_ending
from dotagent.tools.base import ToolResult
from dotagent.tools.meta import FINISH_TOOL

type Completion = Literal["fewest", "most"]
type EvidenceVerdict = Literal["passes", "send_back", "unverified", "ended_otherwise"]
type Agreement = Literal["yes", "no", "undetermined"]
# What the record lacked where the two edges were drawn.
type Unknown = Literal["read_back", "unheld_write", "result_cut", "command_masked", "script_unread"]
# Why the evidence end is not replayed for a run.
type NotReplayed = Literal["opencode", "chat", "not_recovered", "no_finish", "finish_failed", "ended_otherwise"]

NOT_REPLAYED_WORDS: dict[NotReplayed, str] = {
    "opencode": "a run in OpenCode has no evidence end",
    "chat": "a chat has no evidence end",
    "not_recovered": "the trace is not recovered",
    "no_finish": "no finish with a result on record",
    "finish_failed": "the run's own finish said it failed",
    "ended_otherwise": "the run did not end where the evidence end decides (stopped, cut, failed, handed back)",
}
UNKNOWN_WORDS: dict[Unknown, str] = {
    "read_back": "whether a write read its file back (not recorded)",
    "unheld_write": "whether a failed write changed its file (not recorded)",
    "result_cut": "the part of a command's result the event cut",
    "command_masked": "a command line with a masked part",
    "script_unread": "a script in the page the event cut or masked",
}

# The endings that come after the evidence end let a finish with success through: the goal check's and an owner wait's.
_PASSED_ENDINGS: frozenset[str] = frozenset(
    {
        "finished",
        "owner_wait",
        "goal_check_refused",
        "goal_check_unavailable",
        "unmet_evidence",
        "provider_refusal",
        "malformed_verdict",
        "unavailable",
    }
)
_COMPLETIONS: tuple[Completion, Completion] = ("fewest", "most")
# A script that only reads its page, and one that is no read (``agent.page_script.reads`` takes no empty script).
_READING_SCRIPT: str = "document.title"
_ACTING_SCRIPT: str = ""


class EvidenceReplay(FrozenModel):
    """The evidence end of one run, as recorded and as today's code decides it. ``reproduced`` compares the verdict at
    the run's last finish; ``reminder_agrees`` compares the acts today's fold holds open where the run was sent back
    with the acts the run's loop held open there. ``open_acts`` are today's at the last finish, at the ``most`` edge."""

    run_id: str
    replayed: bool
    not_replayed: NotReplayed | None
    recorded: EvidenceVerdict | None
    fewest: EvidenceVerdict | None
    most: EvidenceVerdict | None
    reproduced: Agreement | None
    reminder_agrees: Agreement | None
    unknowns: tuple[Unknown, ...]
    open_acts: tuple[OpenAct, ...]


def _agreement(fewest: bool, most: bool) -> Agreement:
    if fewest and most:
        return "yes"
    if not fewest and not most:
        return "no"
    return "undetermined"


def _reply_order(calls: Sequence[RecordedCall], step: RecordedStep | None) -> list[RecordedCall]:
    """The calls of one step in the order of its reply; calls of one name keep the order of their events (overlapping
    calls are of read-only tools, whose order the fold does not read)."""
    if step is None:
        return list(calls)
    places: dict[str, list[int]] = {}
    for index, name in enumerate(step.tools):
        places.setdefault(name, []).append(index)
    taken: dict[str, int] = {}
    keyed: list[tuple[int, int, RecordedCall]] = []
    for position, call in enumerate(calls):
        seen: int = taken.get(call.tool, 0)
        taken[call.tool] = seen + 1
        slots: list[int] = places.get(call.tool, [])
        keyed.append((slots[seen] if seen < len(slots) else len(step.tools) + position, position, call))
    return [call for _, _, call in sorted(keyed, key=lambda item: (item[0], item[1]))]


def _with_nested(call: RecordedCall, calls: Sequence[RecordedCall]) -> list[RecordedCall]:
    inner: list[RecordedCall] = [other for other in calls if other.parent_call_id == call.call_id]
    return [call, *(nested for child in inner for nested in _with_nested(child, calls))]


def folded_order(run: RecordedRun) -> list[RecordedCall]:
    """The calls of ``run`` that ended, in the order its loop folded them into the run's facts."""
    ended: list[RecordedCall] = [call for call in run.calls if call.result is not None and not call.native]
    top: list[RecordedCall] = [call for call in ended if call.parent_call_id is None]
    if run.harness == "dot":
        top = [call for call in top if call.step != DOTS_OWN_STEP]
    if run.harness == "claude_code":
        return sorted(top, key=lambda call: call.result.event_id if call.result is not None else 0)
    steps: dict[int, RecordedStep] = {step.number: step for step in run.steps}
    order: list[RecordedCall] = []
    numbers: list[int | None] = list(dict.fromkeys(call.step for call in top))
    for number in numbers:
        of_step: list[RecordedCall] = [call for call in top if call.step == number]
        for call in _reply_order(of_step, None if number is None else steps.get(number)):
            order.extend(_with_nested(call, ended))
    return order


def _written_names(run: RecordedRun) -> tuple[str, ...]:
    """The names of the files the run's calls wrote: what a cut command's result may have shown lines of."""
    return tuple(
        sorted(
            {
                os.path.basename(call.result.action.target)
                for call in run.calls
                if call.result is not None and call.result.action is not None and call.result.action.kind == "write"
            }
            - {""}
        )
    )


def _unknowns(call: RecordedCall) -> tuple[Unknown, ...]:
    """What the record lacks of ``call`` that the fold reads."""
    result: RecordedResult | None = call.result
    if result is None or result.action is None or result.handed_off:
        return ()
    action: ActionInfo = result.action
    found: list[Unknown] = []
    if action.kind == "write":
        found.append("read_back" if result.ok else "unheld_write")
    if action.kind == "shell" and result.ok:
        if result.text_cut:
            found.append("result_cut")
        if "***" in action.target:
            found.append("command_masked")
    if action.tool in ("browser_eval", "safari_eval") and "script" in call.cut_arguments:
        found.append("script_unread")
    return tuple(found)


def _outcome(call: RecordedCall, completion: Completion, written: Sequence[str]) -> ToolOutcome:
    """The outcome of ``call`` as the run's loop folded it, what the record lacks drawn at ``completion``'s edge."""
    result: RecordedResult | None = call.result
    if result is None:
        raise ValueError(f"call {call.call_id} has no result to fold")
    fewest: bool = completion == "fewest"
    unknowns: tuple[Unknown, ...] = _unknowns(call)
    text: str = result.text
    if fewest and ("result_cut" in unknowns or "command_masked" in unknowns):
        text = "\n".join([text, *(f"{name}:" for name in written)])
    action: ActionInfo | None = result.action
    if action is not None and "script_unread" in unknowns:
        action = action.model_copy(update={"body": _READING_SCRIPT if fewest else _ACTING_SCRIPT})
    tool_result: ToolResult = ToolResult(
        text=text,
        images=(),
        is_error=not result.ok,
        refused=result.refused,
        steered=result.steered,
        tally=result.tally,
        read_back=fewest and "read_back" in unknowns,
        unheld_write=not fewest and "unheld_write" in unknowns,
    )
    return ToolOutcome(
        call=ToolCall(id=call.call_id, name=call.tool, arguments=call.arguments),
        result=tool_result,
        seconds=0.0,
        action=action,
        refused=result.handed_off,
    )


def facts_before(run: RecordedRun, event_id: int, completion: Completion) -> RunFacts:
    """The facts today's fold holds after the calls of ``run`` whose results came before the event ``event_id``."""
    written: tuple[str, ...] = _written_names(run)
    outcomes: list[ToolOutcome] = [
        _outcome(call, completion, written)
        for call in folded_order(run)
        if call.result is not None and call.result.event_id < event_id
    ]
    return with_outcomes(new_facts(), outcomes)


def _verdict(decided: RunOutcome | SendBack | None) -> EvidenceVerdict:
    if decided is None:
        return "passes"
    if isinstance(decided, SendBack):
        return "send_back"
    return "unverified" if classify_ending(decided.status, decided.result) == "unverified" else "ended_otherwise"


def _last_finish(run: RecordedRun) -> RecordedCall | None:
    """The finish the run ended on: on the Claude plan the newest call when it is a finish (a later call drops it,
    ``_watched_call``), in Dot's loop the newest finish that went through."""
    order: list[RecordedCall] = [call for call in folded_order(run) if call.parent_call_id is None]
    finishes: list[RecordedCall] = [
        call for call in order if call.tool == FINISH_TOOL and call.result is not None and call.result.ok
    ]
    if run.harness == "claude_code":
        return order[-1] if order and order[-1] in finishes else None
    return finishes[-1] if finishes else None


def _success(finish: RecordedCall | None) -> bool:
    """Whether the run proposed to end done: its finish said success, or, on the Claude plan, it ended its turn with
    no finish after its last call (``settle`` takes the reply as a done answer)."""
    if finish is None:
        return True
    success: JsonValue = finish.arguments.get("success")
    return success is True


def _recorded(run: RecordedRun) -> EvidenceVerdict | None:
    ending: str = run.header.ending
    if ending == "unverified":
        return "unverified"
    return "passes" if ending in _PASSED_ENDINGS else None


def _not_replayed(run: RecordedRun, reason: NotReplayed) -> EvidenceReplay:
    return EvidenceReplay(
        run_id=run.header.id,
        replayed=False,
        not_replayed=reason,
        recorded=_recorded(run),
        fewest=None,
        most=None,
        reproduced=None,
        reminder_agrees=None,
        unknowns=(),
        open_acts=(),
    )


def _why_not(run: RecordedRun, finish: RecordedCall | None) -> NotReplayed | None:
    if run.harness == "opencode":
        return "opencode"
    if run.header.mode == "chat":
        return "chat"
    if not trace_recovered(run):
        return "not_recovered"
    if finish is None and run.harness == "dot":
        return "no_finish"
    if not _success(finish):
        return "finish_failed"
    if _recorded(run) is None:
        return "ended_otherwise"
    return None


def _acts(facts: RunFacts) -> frozenset[tuple[str, str, str]]:
    return frozenset((act.kind, act.tool, act.target) for act in facts.open_acts)


def replay_evidence(run: RecordedRun) -> EvidenceReplay:
    """The evidence end of ``run`` decided again by today's code, at both edges of what its record allows."""
    finish: RecordedCall | None = _last_finish(run)
    why: NotReplayed | None = _why_not(run, finish)
    if why is not None:
        return _not_replayed(run, why)
    recorded: EvidenceVerdict | None = _recorded(run)
    answer: JsonValue = None if finish is None else finish.arguments.get("answer")
    ended: RunOutcome = RunOutcome(status="done", result=answer if isinstance(answer, str) else "", needs="")
    end_at: int = max((call.result.event_id for call in run.calls if call.result is not None), default=0) + 1
    final: dict[Completion, RunFacts] = {edge: facts_before(run, end_at, edge) for edge in _COMPLETIONS}
    reminded: bool = bool(run.reminders)
    verdicts: dict[Completion, EvidenceVerdict] = {
        edge: _verdict(evidence_end(final[edge], ended, reminded)) for edge in _COMPLETIONS
    }
    agrees: Agreement | None = None
    if run.reminders:
        first: RecordedReminder = run.reminders[0]
        expected: frozenset[tuple[str, str, str]] = frozenset(
            (act.kind, act.tool, act.target) for act in first.open_acts
        )
        at_reminder: dict[Completion, frozenset[tuple[str, str, str]]] = {
            edge: _acts(facts_before(run, first.event_id, edge)) for edge in _COMPLETIONS
        }
        agrees = _agreement(at_reminder["fewest"] == expected, at_reminder["most"] == expected)
    unknowns: tuple[Unknown, ...] = tuple(
        sorted({unknown for call in folded_order(run) for unknown in _unknowns(call)})
    )
    return EvidenceReplay(
        run_id=run.header.id,
        replayed=True,
        not_replayed=None,
        recorded=recorded,
        fewest=verdicts["fewest"],
        most=verdicts["most"],
        reproduced=_agreement(verdicts["fewest"] == recorded, verdicts["most"] == recorded),
        reminder_agrees=agrees,
        unknowns=unknowns,
        open_acts=final["most"].open_acts,
    )
