"""What one sample of a task leaves (item 3031), counted from the events of its run and the times the harness took
around it. Pure: it reads events and returns records.

The definitions the table rests on:

- ``wall_s``: from the harness handing the goal to the run manager until the run is over.
- ``first_useful_s``: from the same start until the first tool call that went through whose result holds the task's
  ``marker`` (the page or window the work starts from has been read); with an empty marker, the first call that went
  through. ``None`` when no call did.
- ``verified_finish_s``: ``wall_s``, but only when the harness's own read-back of the end state holds once the run is
  over; ``None`` otherwise. A run that says it is done and left the wrong state has none.
- ``model_s``: the seconds of the run's model calls. ``tool_s``: the seconds its tool calls spent in their tool
  (``ran_s``). ``approval_s``: the seconds they waited at the gate for an approval or the main model's answer
  (``waited_s``). ``around_s``: what Dot spends around a call (the policy, masking, saving). ``other_s``: the rest of
  the wall time (the loop between steps, queueing, storing), never below zero.
- ``turns``: the model calls that were a step of the run. ``wrong_targets``: steps of act calls that failed or whose
  own check was contradicted. ``duplicate_calls``: acting calls that repeat an earlier identical call that had gone
  through. ``interventions``: approvals asked of a person, questions put to them, and the run's own calls of
  ask_user."""

import json
import math
import statistics
from collections.abc import Iterable, Sequence

from pydantic import JsonValue

from dotagent.agent.approvals import QUESTION_LEFT_EVENT, STAYS_KEY
from dotagent.core.types import FrozenModel
from dotagent.evals.metrics import model_calls
from dotagent.evals.perf.types import Group, Surface
from dotagent.store.models import EventRecord
from dotagent.store.stats import ACT_TOOLS
from dotagent.tools.meta import ASK_USER_TOOL

# The tools whose calls change something, so that repeating one is a duplicate action.
_ACTING: frozenset[str] = ACT_TOOLS | {"shell"}
_INTERVENTION_EVENTS: frozenset[str] = frozenset({"approval_requested", QUESTION_LEFT_EVENT})
# The fewest samples at which a 95th percentile is shown as a result: below it one slow sample is the whole figure.
FIRM_SAMPLES: int = 20
_PERCENT: float = 0.95


class Split(FrozenModel):
    """Where a run's wall time went, in seconds."""

    model_s: float
    tool_s: float
    approval_s: float
    around_s: float
    other_s: float


class Counts(FrozenModel):
    """What a run did, counted."""

    turns: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    wrong_targets: int
    duplicate_calls: int
    interventions: int


class Sample(FrozenModel):
    """One run of one task, whether it passed or not. ``attempt`` numbers the samples of the task from 1; ``failure`` is
    what the read-back or the harness found wrong (empty for a pass); ``duplicate_effects`` are the requests or events
    the end state holds beyond what the task needs. ``prior`` is whether an earlier run of the base task came first in
    the same home. ``cost_usd`` is ``None`` when no price was given."""

    task_id: str
    surface: Surface
    group: Group
    attempt: int
    model: str
    passed: bool
    status: str
    cut: str
    failure: str
    prior: bool
    wall_s: float
    first_useful_s: float | None
    verified_finish_s: float | None
    split: Split
    counts: Counts
    duplicate_effects: int
    cost_usd: float | None
    # Each tool's calls of the run, the seconds each spent in its tool (``ran_s``), in the order they were made.
    tools: dict[str, tuple[float, ...]]


class Stat(FrozenModel):
    """The numbers of one measurement over ``n`` samples. ``p95`` is nearest-rank and ``firm`` says whether ``n`` is
    enough to show it as a result (:data:`FIRM_SAMPLES`)."""

    n: int
    median: float | None
    p95: float | None
    firm: bool


def stat_of(values: Sequence[float]) -> Stat:
    """The median and the nearest-rank 95th percentile of ``values``; none for no values."""
    if not values:
        return Stat(n=0, median=None, p95=None, firm=False)
    ordered: list[float] = sorted(values)
    rank: int = math.ceil(len(ordered) * _PERCENT) - 1
    return Stat(
        n=len(ordered),
        median=round(statistics.median(ordered), 3),
        p95=round(ordered[rank], 3),
        firm=len(ordered) >= FIRM_SAMPLES,
    )


def _number(value: JsonValue) -> float:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0.0


def _count(value: JsonValue) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _results(events: Iterable[EventRecord]) -> list[EventRecord]:
    return [event for event in events if event.kind == "tool_result"]


def split_of(events: Sequence[EventRecord], wall_s: float) -> Split:
    """Where ``wall_s`` went, by the seconds the events of the run record."""
    model: float = sum(_number(event.data.get("seconds")) for event in model_calls(events))
    results: list[EventRecord] = _results(events)
    tool: float = sum(_number(event.data.get("ran_s")) for event in results)
    approval: float = sum(_number(event.data.get("waited_s")) for event in results)
    whole: float = sum(_number(event.data.get("seconds")) for event in results)
    around: float = max(0.0, whole - tool - approval)
    other: float = max(0.0, wall_s - model - whole)
    return Split(
        model_s=round(model, 3),
        tool_s=round(tool, 3),
        approval_s=round(approval, 3),
        around_s=round(around, 3),
        other_s=round(other, 3),
    )


def tool_times(events: Sequence[EventRecord]) -> dict[str, tuple[float, ...]]:
    """The seconds each call of each tool spent in its tool, by tool name, in the order of the calls."""
    found: dict[str, list[float]] = {}
    for event in _results(events):
        found.setdefault(str(event.data.get("tool")), []).append(_number(event.data.get("ran_s")))
    return {name: tuple(seconds) for name, seconds in found.items()}


def _wrong_targets(results: Sequence[EventRecord]) -> int:
    total: int = 0
    for event in results:
        tally: JsonValue = event.data.get("tally")
        if event.data.get("tool") in ACT_TOOLS and isinstance(tally, dict):
            total += _count(tally.get("failed")) + _count(tally.get("contradicted"))
    return total


def _signature(event: EventRecord) -> str:
    return f"{event.data.get('tool')}:{json.dumps(event.data.get('args'), sort_keys=True, default=str)}"


def duplicate_calls(events: Sequence[EventRecord]) -> int:
    """The acting calls of a run that repeat an earlier identical call that had gone through."""
    went_through: dict[str, bool] = {
        str(event.data.get("call_id")): event.data.get("ok") is True for event in _results(events)
    }
    done: set[str] = set()
    repeats: int = 0
    for event in events:
        if event.kind != "tool_call" or event.data.get("tool") not in _ACTING:
            continue
        signature: str = _signature(event)
        repeats += signature in done
        if went_through.get(str(event.data.get("call_id"))):
            done.add(signature)
    return repeats


def counts_of(events: Sequence[EventRecord]) -> Counts:
    """What the run did, from its events."""
    calls: list[EventRecord] = model_calls(events)
    return Counts(
        turns=sum(1 for event in calls if event.data.get("purpose", "step") == "step"),
        tool_calls=sum(1 for event in events if event.kind == "tool_call"),
        input_tokens=sum(_count(event.data.get("input_tokens")) for event in calls),
        output_tokens=sum(_count(event.data.get("output_tokens")) for event in calls),
        cached_tokens=sum(_count(event.data.get("cached_tokens")) for event in calls),
        wrong_targets=_wrong_targets(_results(events)),
        duplicate_calls=duplicate_calls(events),
        interventions=sum(
            1 for event in events if event.kind in _INTERVENTION_EVENTS and event.data.get(STAYS_KEY) is not True
        )
        + sum(1 for event in events if event.kind == "tool_call" and event.data.get("tool") == ASK_USER_TOOL),
    )


def first_useful_s(events: Sequence[EventRecord], marker: str, started_at: float) -> float | None:
    """Seconds from ``started_at`` (epoch seconds) to the first tool result that went through and holds ``marker``."""
    for event in _results(events):
        if event.data.get("ok") is True and event.data.get("ran") is True and marker in str(event.data.get("text", "")):
            return round(max(0.0, event.ts - started_at), 3)
    return None


def cost_usd(counts: Counts, per_million: tuple[float, float, float] | None) -> float | None:
    """Dollars of the run's tokens at ``per_million`` (input, output, cached input), ``None`` without a price."""
    if per_million is None:
        return None
    price_in, price_out, price_cached = per_million
    plain: int = max(0, counts.input_tokens - counts.cached_tokens)
    return round((plain * price_in + counts.cached_tokens * price_cached + counts.output_tokens * price_out) / 1e6, 6)
