"""Numbers about the runs that really happened, read from the database file without changing it."""

import math
import re
import sqlite3
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import closing
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from dotagent.agent.cache_report import CacheReport, Mark, StepCall, cache_report
from dotagent.agent.context_parts import ContextParts
from dotagent.core.errors import StoreError
from dotagent.core.types import FrozenModel
from dotagent.llm.calls import CALL_EVENT, CallPurpose
from dotagent.llm.pricing import CostEstimate
from dotagent.llm.types import INVALID_ARGUMENTS_KEY
from dotagent.store.endings import ENDING_LABELS, Ending, classify_ending
from dotagent.store.failed import failed_result_sql
from dotagent.store.models import WORKING_STATUSES, RunStatus
from dotagent.store.results import UsageResults
from dotagent.tools.channels import CHANNELS, Channel, channel_of, is_gui

_STATUS: TypeAdapter[RunStatus] = TypeAdapter(RunStatus)
_PURPOSE: TypeAdapter[CallPurpose] = TypeAdapter(CallPurpose)
_BUSY_TIMEOUT_S: float = 10.0
# The order in which endings with the same number of runs are listed.
_ENDING_ORDER: dict[Ending, int] = {ending: index for index, ending in enumerate(ENDING_LABELS)}

# The share of the step calls whose seconds the second time figure does not exceed.
_SLOW_SHARE: float = 0.9

# The tools whose calls carry a list of steps: a call with one step is a single-action turn.
ACT_TOOLS: frozenset[str] = frozenset({"browser_act", "desktop_act", "safari_act"})
# The step bands of the slowdown curve: the first step of each; the last band is open.
_BAND_STARTS: tuple[int, ...] = (1, 6, 11, 21, 41)
# The web tools whose failures are told apart by cause.
WEB_TOOLS: frozenset[str] = frozenset({"web_fetch", "web_search", "web_crawl", "web_extract"})
# The first words of the result of a call whose arguments did not fit the tool (``tools/base.py``): a turn lost to it.
REJECTED_PREFIX: str = "Invalid arguments for "
# Compactions are given per this many steps.
_PER_STEPS: int = 100
# The notes listed by how many runs were handed them.
_NOTES_SHOWN: int = 10
# How much of a failed result's text the statistics read: the cause is in its first line.
_FAILURE_CHARS: int = 200
# The scope of the rows: the runs created since a time, or one run.
_SINCE_SCOPE: str = "r.created_at >= ?"
_RUN_SCOPE: str = "r.id = ?"

# The runs, with those whose chats were deleted, as the ledger of item 1323 keeps them (numbers, no answer): a run is in
# one of the two, never both, as the delete writes its row in the transaction that deletes it.
_ALL_RUNS: str = """
(SELECT model, status, result, steps, input_tokens, output_tokens, id, created_at, finished_at,
        end_reason FROM runs
 UNION ALL
 SELECT model, status, '', steps, input_tokens, output_tokens, id, created_at, finished_at,
        end_reason FROM run_ledger)
"""
_RUNS_SQL: str = (
    "SELECT r.model, r.status, r.result, r.steps, r.input_tokens, r.output_tokens, r.id, r.created_at, r.finished_at,"
    " r.end_reason"
    f" FROM {_ALL_RUNS} AS r WHERE {{scope}}"
)
# One row per model call of the runs: the model of its run, the run, what the call was for, its seconds, the tokens the
# provider served from its cache, whether it got a reply (no error) and its input tokens.
_CALLS_SQL: str = """
SELECT r.model, r.id, json_extract(e.data, '$.purpose'), json_extract(e.data, '$.seconds'),
       json_extract(e.data, '$.cached_tokens'), json_extract(e.data, '$.error') IS NULL,
       json_extract(e.data, '$.input_tokens'), COALESCE(json_extract(e.data, '$.cache_write_tokens'), 0)
FROM runs r JOIN events e ON e.run_id = r.id
WHERE {scope} AND e.kind = ?
"""
_ACTS: str = ", ".join(f"'{name}'" for name in sorted(ACT_TOOLS))
# One row per act call (:data:`ACT_TOOLS`) that came back: the model of its run, the site it acted on (the page's host
# or the application), the steps it carried (NULL for a call recorded before they were counted), whether it worked and
# its seconds.
_ACTS_SQL: str = f"""
SELECT r.model, json_extract(e.data, '$.site'), json_extract(e.data, '$.steps'), json_extract(e.data, '$.ok'),
       json_extract(e.data, '$.seconds')
FROM runs r JOIN events e ON e.run_id = r.id
WHERE {{scope}} AND e.kind = 'tool_result' AND json_extract(e.data, '$.tool') IN ({_ACTS})
"""
# One row per step of the runs: the model of its run, the step's number in its run, the seconds its model call took
# and the input tokens it sent (NULL for a step recorded before that was measured).
_STEPS_SQL: str = """
SELECT r.model, json_extract(e.data, '$.step'), json_extract(e.data, '$.seconds'),
       json_extract(e.data, '$.input_tokens')
FROM runs r JOIN events e ON e.run_id = r.id
WHERE {scope} AND e.kind = 'assistant'
"""
# A failed call (item 1722): ``"ok": false`` and not a call Dot's own rule turned another way.
_FAILED: str = failed_result_sql("e.data")
# One row per tool call of the runs that came back: the model of its run, the tool, whether it worked (``"ok": false``
# is a failed call), its seconds, the part of them it spent at the gate (NULL for a call recorded before that was
# measured) and the start of its text, where the cause of a failure is.
_TOOLS_SQL: str = f"""
SELECT r.model, json_extract(e.data, '$.tool'), NOT {_FAILED}, json_extract(e.data, '$.seconds'),
       json_extract(e.data, '$.waited_s'), substr(json_extract(e.data, '$.text'), 1, {_FAILURE_CHARS})
FROM runs r JOIN events e ON e.run_id = r.id
WHERE {{scope}} AND e.kind = 'tool_result'
"""
# One row per note the runs were handed: the note, the runs handed it, and how many of them ended done.
_USES_SQL: str = """
SELECT u.memory_id, COUNT(DISTINCT u.run_id), COUNT(DISTINCT CASE WHEN u.status = 'done' THEN u.run_id END)
FROM runs r JOIN memory_uses u ON u.run_id = r.id
WHERE {scope}
GROUP BY u.memory_id
"""
# One row: how many runs were handed a note.
_RUNS_HANDED_SQL: str = """
SELECT COUNT(DISTINCT u.run_id) FROM runs r JOIN memory_uses u ON u.run_id = r.id WHERE {scope}
"""
# One row per run and site: the act calls of the run on the site, counted.
_RUN_ACTS_SQL: str = f"""
SELECT r.id, json_extract(e.data, '$.site'), COUNT(*)
FROM runs r JOIN events e ON e.run_id = r.id
WHERE {{scope}} AND e.kind = 'tool_result' AND json_extract(e.data, '$.tool') IN ({_ACTS})
GROUP BY r.id, json_extract(e.data, '$.site')
"""
# One row per run that read a learned skill (or a playbook of before item 92) with the skill tool.
_PLAYBOOK_READS_SQL: str = """
SELECT DISTINCT r.id
FROM runs r JOIN events e ON e.run_id = r.id
WHERE {scope} AND e.kind = 'tool_call' AND json_extract(e.data, '$.tool') = 'skill'
  AND (json_extract(e.data, '$.args.name') LIKE 'learned-%' OR json_extract(e.data, '$.args.name') LIKE 'taught-%'
       OR json_extract(e.data, '$.args.name') LIKE 'playbook-%')
"""
# One row per model: the events of its runs, counted, with the counts the ledger kept of the runs of deleted chats
# (item 1323). A tool result with ``"ok": false`` that is not ``steered`` is a failed call (item 1722).
_EVENTS_SQL: str = f"""
SELECT model, SUM(calls), SUM(errors), SUM(invalid), SUM(stalls), SUM(compactions) FROM (
    SELECT r.model AS model,
           COALESCE(SUM(e.kind = 'tool_call'), 0) AS calls,
           COALESCE(SUM(e.kind = 'tool_result' AND {_FAILED}), 0) AS errors,
           COALESCE(SUM(e.kind = 'tool_call' AND instr(e.data, ?) > 0), 0) AS invalid,
           COALESCE(SUM(e.kind = 'stall'), 0) AS stalls,
           COALESCE(SUM(e.kind = 'compacted'), 0) AS compactions
    FROM runs r JOIN events e ON e.run_id = r.id
    WHERE {{scope}}
    GROUP BY r.model
    UNION ALL
    SELECT r.model, r.tool_calls, r.tool_errors, r.invalid_arguments, r.stalls, r.compactions FROM run_ledger r
    WHERE {{scope}}
)
GROUP BY model
"""
# The counts of the events of each of some runs, one row per run that has events (``{runs}``: one ``?`` per run, then
# the key of arguments that were not JSON). A failed tool result without a risk was refused before anything ran (an
# unknown tool, a tool of another mode, arguments that were not JSON or did not fit).
_RUN_COUNTS_SQL: str = f"""
SELECT e.run_id,
       COALESCE(SUM(e.kind = 'tool_call'), 0),
       COALESCE(SUM(e.kind = 'tool_result' AND {_FAILED}), 0),
       COALESCE(SUM(e.kind = 'tool_result' AND {_FAILED}
                    AND json_extract(e.data, '$.risk') = ''), 0),
       COALESCE(SUM(e.kind = 'tool_call' AND instr(e.data, ?) > 0), 0),
       COALESCE(SUM(e.kind = 'assistant' AND trim(json_extract(e.data, '$.text')) = ''
                    AND json_array_length(e.data, '$.tool_calls') = 0), 0),
       COALESCE(SUM(e.kind = 'stall'), 0),
       COALESCE(SUM(e.kind = 'compacted'), 0)
FROM events e WHERE e.run_id IN ({{runs}}) GROUP BY e.run_id
"""


class EndingCount(FrozenModel):
    ending: Ending
    runs: int


class CallSample(FrozenModel):
    """One model call as the statistics count it: the model of its run (the review or main model may have answered
    it), the run, what it was for, its seconds, the tokens the provider served from its cache and whether it got a
    reply (a call that failed or was cut off did not)."""

    model: str
    run_id: str
    purpose: CallPurpose
    seconds: float
    cached_tokens: int
    answered: bool
    input_tokens: int
    # What the provider wrote to its cache (item 1742); 0 for a call recorded before it was counted.
    cache_write_tokens: int = 0


class ActSample(FrozenModel):
    """One act call that came back: the model of its run, the site it acted on (the page's host for the browser, the
    application for the desktop), the steps it carried, whether it worked and its seconds."""

    model: str
    site: str
    steps: int
    ok: bool
    seconds: float


class StepSample(FrozenModel):
    """One step of a run: the model of its run, the step's number in its run, the seconds its model call took and the
    input tokens it sent (``None`` for a step recorded before they were)."""

    model: str
    step: int
    seconds: float
    input_tokens: int | None


class ToolSample(FrozenModel):
    """One tool call that came back: the model of its run, its tool, whether it worked, its seconds, the part of them it
    spent at the gate (an approval, the main model's answer; 0 for a call recorded before that was measured) and the
    start of its text, where the cause of a failure is."""

    model: str
    tool: str
    ok: bool
    seconds: float
    waited_s: float
    text: str


type FailureCause = Literal["not_found", "throttled", "blocked", "transit", "rejected_arguments", "other"]


class WebFailures(FrozenModel):
    """The failed calls of the web tools (:data:`WEB_TOOLS`) by cause: a page or host that is not there (HTTP 404, an
    unresolved name: an address the model guessed), a site that limits the machine (HTTP 429, DuckDuckGo's bot check),
    a site that refuses (HTTP 401, 403), a request that failed in transit, and the rest. A call refused for its
    arguments is counted in :attr:`ModelStats.rejected_arguments`, not here."""

    not_found: int
    throttled: int
    blocked: int
    transit: int
    other: int


class SearchCount(FrozenModel):
    """How many searches one engine answered (the first line of a ``web_search`` result names it)."""

    engine: str
    searches: int


_SEARCH_ANSWER: re.Pattern[str] = re.compile(r"^(?:\d+ results|No results) for .* from ([a-z]+)")


def search_counts(samples: Sequence[ToolSample]) -> tuple[SearchCount, ...]:
    """The searches that came back, by the engine that answered, most first."""
    engines: Counter[str] = Counter()
    for sample in samples:
        if sample.tool != "web_search" or not sample.ok:
            continue
        match: re.Match[str] | None = _SEARCH_ANSWER.match(sample.text.splitlines()[0] if sample.text else "")
        if match is not None:
            engines[match.group(1)] += 1
    return tuple(SearchCount(engine=engine, searches=count) for engine, count in engines.most_common())


class CompactionStats(FrozenModel):
    """How often the runs compacted and what it cost: the compactions, their number per 100 steps (``None`` without
    a step), their seconds and the share of the model seconds they took (``None`` without a timed call)."""

    compactions: int
    per_100_steps: float | None
    seconds: float
    share: float | None


class DelegationStats(FrozenModel):
    """The ``delegate`` calls that came back and the seconds the delegating runs waited for them in all."""

    runs: int
    seconds: float


class TimeStats(FrozenModel):
    """Where the time of the runs of one model went, from the model calls they recorded. A run made before the calls
    were measured recorded none and is left out: ``timed_runs`` counts the runs the numbers come from. The seconds
    count every call; the step median and 90th percentile only the steps that got a reply (a stop or a timeout that cut
    one off says nothing about how fast the model answers), ``None`` without one. A side call is any call but a step
    (the compactions too)."""

    timed_runs: int
    model_seconds: float
    step_seconds_median: float | None
    step_seconds_p90: float | None
    compaction_seconds: float
    side_call_seconds: float
    cached_tokens: int
    cached_share: float | None
    # The input the provider read at full price (not from its cache), and the input weighed as it is billed: a cached
    # token at CACHED_TOKEN_WEIGHT of a fresh one (item 1218). Raw input overstated a DeepSeek bill about six times
    # (93.5 % cached), and a change that breaks the cache shows here and not in the raw count.
    fresh_tokens: int
    weighted_tokens: float
    # What the providers wrote to their caches (item 1742), inside the input; 0 where a provider reports none.
    cache_write_tokens: int = 0


# What a cached input token costs against a fresh one: DeepSeek's and most providers' cache discount (Anthropic bills
# cache reads at 0.1x too). An assumption until bills are read, so the table marks the column with it.
CACHED_TOKEN_WEIGHT: float = 0.1


class ActStats(FrozenModel):
    """What the act calls (:data:`ACT_TOOLS`) of some runs did: how many there were, how many carried
    one step (a single-action turn: the model paid a round trip for one click or one keystroke), how many failed and
    the median call. Calls recorded before their steps were counted are left out."""

    acts: int
    single: int
    failed: int
    seconds_median: float | None


class StepBand(FrozenModel):
    """The model-call seconds and the input tokens of the steps whose number in their run falls in a band (``last`` 0:
    open-ended): the slowdown curve of a run and the growth of its context, one band at a time. ``tokens_median`` is
    ``None`` when no step of the band recorded its tokens."""

    first: int
    last: int
    steps: int
    seconds_median: float
    tokens_median: int | None


class SiteOutcomes(FrozenModel):
    """The finished runs that made an act call on a site and how many of them ended done (item 308)."""

    runs: int
    done: int


class SiteStats(FrozenModel):
    """What the act calls on one site (the page's host, or the application) did, and how the runs that made them
    ended (``outcomes``)."""

    site: str
    acts: ActStats
    outcomes: SiteOutcomes


class DayOutcomes(FrozenModel):
    """The finished runs of one day (the day each started, in the Mac's zone) that made an act call on a site, and how
    many of them ended done (item 308): how the browser and the desktop work goes from day to day."""

    day: str
    runs: int
    done: int


class ToolStats(FrozenModel):
    """What the calls of one tool cost in the runs of every model. ``waited_s`` is the part of ``seconds_total`` spent
    at the gate."""

    tool: str
    calls: int
    failed: int
    seconds_total: float
    seconds_median: float
    waited_s: float


class ChannelStats(FrozenModel):
    """What the calls of one channel (:mod:`dotagent.tools.channels`) did in the runs of every model."""

    channel: Channel
    calls: int
    failed: int
    seconds_total: float


class ModelStats(FrozenModel):
    """What the runs of one model did."""

    model: str
    runs: int
    endings: tuple[EndingCount, ...]
    steps: int
    input_tokens: int
    output_tokens: int
    tool_calls: int
    tool_errors: int
    invalid_arguments: int
    rejected_arguments: int
    stalls: int
    compaction: CompactionStats
    web: WebFailures
    searches: tuple[SearchCount, ...]
    delegation: DelegationStats
    time: TimeStats
    acts: ActStats
    bands: tuple[StepBand, ...]


class PlanWindowSeen(FrozenModel):
    """A window of the owner's Claude plan as a step of a run last recorded it (``assistant.plan_window``, item 1403):
    its ``kind`` (``five_hour``, ``seven_day``), whether a call is allowed (``status``), how much of it is used (0 to 1,
    ``None`` when the plan did not say), when it resets (epoch seconds, ``None`` when not said) and when the step was
    taken. What the plan says of its price: it has none per call, a window that fills."""

    kind: str
    status: str
    utilization: float | None
    resets_at: float | None
    seen_at: float


class RunCosts(FrozenModel):
    """What one run cost and where it went: its minutes of wall time (to its end, or to now while it works), the numbers
    of its model (as :class:`ModelStats` counts them for one run), its tool calls' seconds and the part spent at the
    gate, and its tools, the slowest first.
    ``plan_window`` is the window of the Claude plan its newest step recorded (item 1403), ``None`` for a run that did
    not run on the plan."""

    run_id: str
    status: RunStatus
    minutes: float
    stats: ModelStats
    tool_seconds: float
    waited_s: float
    tools: tuple[ToolStats, ...]
    plan_window: PlanWindowSeen | None = None
    # What the provider's cache did for the run and why a cold step was cold (item 1742); ``None`` for a run with no
    # measured step.
    cache: CacheReport | None = None
    # What the run's own tokens cost in dollars (item 1856), given by the route that has the prices.
    cost: CostEstimate | None = None


class UsageDay(FrozenModel):
    """What the runs created on one local day used (item 1403): how many, their steps, the tokens sent to and written
    by their models, and their minutes of wall time (to their end, or to now for one at work). ``day`` is
    ``YYYY-MM-DD``."""

    day: str
    runs: int
    steps: int
    input_tokens: int
    output_tokens: int
    minutes: float
    # What the day's tokens cost in dollars (item 1856), given by the route that has the prices.
    cost: CostEstimate | None = None


class TopRun(FrozenModel):
    """One of the runs that used the most tokens in the period of :class:`Usage` (item 1731): its id and chat,
    the start of its goal, its source, model, status and steps, its tokens (input and output, its own: a helper is a run
    of its own) and when it began."""

    run_id: str
    thread_id: str
    goal: str
    source: str
    model: str
    status: str
    steps: int
    tokens: int
    created_at: float
    # What its tokens cost in dollars (item 1856), given by the route that has the prices.
    cost: CostEstimate | None = None


class Usage(FrozenModel):
    """What the owner's runs used over the last days (item 1403, ``GET /api/usage``): one :class:`UsageDay` for each day
    from the oldest to today, a day with no run among them with zeros, the last window of the Claude plan each kind of
    window was seen in (the newest step that recorded one in the period), the newest first, and the runs that used the
    most."""

    days: tuple[UsageDay, ...]
    windows: tuple[PlanWindowSeen, ...]
    # The runs of the period that used the most tokens, the most first (item 1731).
    top_runs: tuple[TopRun, ...] = ()
    # What the period's runs came to beside what they spent (item 2139), given by the route that has the prices.
    results: UsageResults | None = None


class NoteScore(FrozenModel):
    """One note the runs were handed: how many runs, and how many of them ended done."""

    memory_id: str
    handed: int
    done: int


class RunGroup(FrozenModel):
    """Runs on one host that did or did not read its playbook: how many, and their act calls and seconds per run."""

    runs: int
    acts_per_run: float
    seconds_per_run: float


class PlaybookComparison(FrozenModel):
    """On one host, the runs that read its playbook against the ones that did not (both groups non-empty)."""

    host: str
    read: RunGroup
    unread: RunGroup


class LearningStats(FrozenModel):
    """What the runs of the window were handed: the notes handed to runs with how those runs ended (the most handed
    first, at most ``_NOTES_SHOWN``); the runs that read a playbook, and per host the comparison of item 89."""

    runs_handed_notes: int
    notes: tuple[NoteScore, ...]
    runs_reading_playbooks: int
    comparisons: tuple[PlaybookComparison, ...]


class RunStatistics(FrozenModel):
    """The statistics of the runs in a window: per model, the busiest first; per tool, the slowest in all first; per
    site, the one with the most act calls first; and what the runs learned."""

    models: tuple[ModelStats, ...]
    tools: tuple[ToolStats, ...]
    sites: tuple[SiteStats, ...]
    days: tuple[DayOutcomes, ...]
    channels: tuple[ChannelStats, ...]
    learning: LearningStats


class _EventCounts(FrozenModel):
    tool_calls: int
    tool_errors: int
    invalid_arguments: int
    stalls: int
    compactions: int


class ModelProfile(FrozenModel):
    """How reliably one model worked in its newest finished runs. ``refused_calls`` were refused before anything ran
    (an unknown tool, a tool of another mode, arguments that were not JSON or did not fit the tool): they measure the
    model, whereas a failed call may be the environment's doing. ``empty_replies`` had neither text nor a tool call."""

    model: str
    runs: int
    steps: int
    tool_calls: int
    tool_errors: int
    refused_calls: int
    invalid_arguments: int
    empty_replies: int
    stalls: int
    compactions: int


# The newest finished runs a model's profile is read over, each with its steps and how many events it holds, counted on
# the index alone (item 1918): a finished run's counts change only when its events do, so they are kept by that number.
_PROFILE_RUNS_SQL: str = (
    "SELECT r.id, r.steps, (SELECT COUNT(*) FROM events AS e WHERE e.run_id = r.id) FROM runs AS r"
    " WHERE r.model = ? AND r.finished_at IS NOT NULL ORDER BY r.created_at DESC LIMIT ?"
)


class ProfileRun(FrozenModel):
    """One of the finished runs a model's profile is read over: its steps and how many events it holds."""

    id: str
    steps: int
    events: int


class RunEventCounts(FrozenModel):
    """What the events of one run count for its model's profile (:class:`ModelProfile`)."""

    tool_calls: int
    tool_errors: int
    refused_calls: int
    invalid_arguments: int
    empty_replies: int
    stalls: int
    compactions: int


_NO_RUN_EVENTS: RunEventCounts = RunEventCounts(
    tool_calls=0, tool_errors=0, refused_calls=0, invalid_arguments=0, empty_replies=0, stalls=0, compactions=0
)


def _read_only(database: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)


def _history_error(database: Path, model: str, error: sqlite3.Error) -> StoreError:
    return StoreError(
        "the run history could not be read", {"database": str(database), "model": model, "error": str(error)}
    )


def read_profile_runs(database: Path, model: str, runs: int) -> tuple[ProfileRun, ...]:
    """The newest ``runs`` finished runs of ``model``, the newest first: what its profile is read over. Read-only,
    blocking."""
    try:
        with closing(_read_only(database)) as connection:
            rows: list[tuple[str, int, int]] = connection.execute(_PROFILE_RUNS_SQL, (model, runs)).fetchall()
    except sqlite3.Error as error:
        raise _history_error(database, model, error) from error
    return tuple(ProfileRun(id=str(run_id), steps=int(steps), events=int(events)) for run_id, steps, events in rows)


def read_run_counts(database: Path, model: str, run_ids: Sequence[str]) -> dict[str, RunEventCounts]:
    """The counts of the events of each of ``run_ids`` (runs of ``model``), every one of them: a run without events
    counts nothing. Read-only, blocking."""
    if not run_ids:
        return {}
    sql: str = _RUN_COUNTS_SQL.format(runs=", ".join("?" * len(run_ids)))
    try:
        with closing(_read_only(database)) as connection:
            rows: list[tuple[str, int, int, int, int, int, int, int]] = connection.execute(
                sql, (INVALID_ARGUMENTS_KEY, *run_ids)
            ).fetchall()
    except sqlite3.Error as error:
        raise _history_error(database, model, error) from error
    found: dict[str, RunEventCounts] = {
        str(row[0]): RunEventCounts(
            tool_calls=int(row[1]),
            tool_errors=int(row[2]),
            refused_calls=int(row[3]),
            invalid_arguments=int(row[4]),
            empty_replies=int(row[5]),
            stalls=int(row[6]),
            compactions=int(row[7]),
        )
        for row in rows
    }
    return {run_id: found.get(run_id, _NO_RUN_EVENTS) for run_id in run_ids}


def profile_of(model: str, runs: Sequence[ProfileRun], counts: Mapping[str, RunEventCounts]) -> ModelProfile:
    """The profile of ``model`` over ``runs``, by the counts of each of their events (``counts``, by run)."""
    taken: list[RunEventCounts] = [counts[run.id] for run in runs]
    return ModelProfile(
        model=model,
        runs=len(runs),
        steps=sum(run.steps for run in runs),
        tool_calls=sum(one.tool_calls for one in taken),
        tool_errors=sum(one.tool_errors for one in taken),
        refused_calls=sum(one.refused_calls for one in taken),
        invalid_arguments=sum(one.invalid_arguments for one in taken),
        empty_replies=sum(one.empty_replies for one in taken),
        stalls=sum(one.stalls for one in taken),
        compactions=sum(one.compactions for one in taken),
    )


def read_model_profile(database: Path, model: str, runs: int) -> ModelProfile:
    """The profile of ``model`` over its newest ``runs`` finished runs. The database is opened read-only, so a running
    daemon is not disturbed. Blocking."""
    recent: tuple[ProfileRun, ...] = read_profile_runs(database, model, runs)
    return profile_of(model, recent, read_run_counts(database, model, [run.id for run in recent]))


class _Rows(FrozenModel):
    """What the statistics are drawn from, as the database returns it."""

    runs: list[tuple[object, ...]]
    events: list[tuple[object, ...]]
    calls: list[tuple[object, ...]]
    tools: list[tuple[object, ...]]
    acts: list[tuple[object, ...]]
    steps: list[tuple[object, ...]]
    uses: list[tuple[object, ...]]
    runs_handed: int
    run_acts: list[tuple[object, ...]]
    playbook_reads: list[tuple[object, ...]]


def _read_rows(database: Path, scope: str, value: float | str) -> _Rows:
    """The runs in ``scope`` (:data:`_SINCE_SCOPE` with a time, :data:`_RUN_SCOPE` with a run id), the counts of their
    events, their model calls, their tool calls, their act calls and their steps. Blocking."""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            return _Rows(
                runs=connection.execute(_RUNS_SQL.format(scope=scope), (value,)).fetchall(),
                events=connection.execute(
                    _EVENTS_SQL.format(scope=scope), (INVALID_ARGUMENTS_KEY, value, value)
                ).fetchall(),
                calls=connection.execute(_CALLS_SQL.format(scope=scope), (value, CALL_EVENT)).fetchall(),
                tools=connection.execute(_TOOLS_SQL.format(scope=scope), (value,)).fetchall(),
                acts=connection.execute(_ACTS_SQL.format(scope=scope), (value,)).fetchall(),
                steps=connection.execute(_STEPS_SQL.format(scope=scope), (value,)).fetchall(),
                uses=connection.execute(_USES_SQL.format(scope=scope), (value,)).fetchall(),
                runs_handed=int(connection.execute(_RUNS_HANDED_SQL.format(scope=scope), (value,)).fetchone()[0]),
                run_acts=connection.execute(_RUN_ACTS_SQL.format(scope=scope), (value,)).fetchall(),
                playbook_reads=connection.execute(_PLAYBOOK_READS_SQL.format(scope=scope), (value,)).fetchall(),
            )
    except sqlite3.Error as error:
        raise StoreError(
            "the run history could not be read", {"database": str(database), "error": str(error)}
        ) from error


def _number(value: object, what: str) -> float:
    """A number that SQLite read out of an event's JSON (an integer or a real)."""
    if isinstance(value, int | float):
        return float(value)
    raise StoreError("an event holds no number where the statistics need one", {"field": what, "value": str(value)})


def _call_samples(rows: list[tuple[object, ...]]) -> list[CallSample]:
    return [
        CallSample(
            model=str(row[0]),
            run_id=str(row[1]),
            purpose=_PURPOSE.validate_python(row[2]),
            seconds=_number(row[3], "seconds"),
            cached_tokens=int(_number(row[4], "cached_tokens")),
            answered=row[5] == 1,
            input_tokens=int(_number(row[6], "input_tokens")),
            cache_write_tokens=int(_number(row[7], "cache_write_tokens")),
        )
        for row in rows
    ]


def _act_samples(rows: list[tuple[object, ...]]) -> list[ActSample]:
    """The act calls whose steps were counted; the ones recorded before that are left out."""
    return [
        ActSample(
            model=str(row[0]),
            site="" if row[1] is None else str(row[1]),
            steps=int(_number(row[2], "steps")),
            ok=row[3] != 0,
            seconds=_number(row[4], "seconds"),
        )
        for row in rows
        if row[2] is not None
    ]


def _step_samples(rows: list[tuple[object, ...]]) -> list[StepSample]:
    """The steps whose model call was timed; the ones recorded before that are left out."""
    return [
        StepSample(
            model=str(row[0]),
            step=int(_number(row[1], "step")),
            seconds=_number(row[2], "seconds"),
            input_tokens=None if row[3] is None else int(_number(row[3], "input_tokens")),
        )
        for row in rows
        if row[2] is not None
    ]


def _tool_samples(rows: list[tuple[object, ...]]) -> list[ToolSample]:
    return [
        ToolSample(
            model=str(row[0]),
            tool=str(row[1]),
            ok=row[2] != 0,
            seconds=_number(row[3], "seconds"),
            waited_s=0.0 if row[4] is None else _number(row[4], "waited_s"),
            text="" if row[5] is None else str(row[5]),
        )
        for row in rows
    ]


def failure_cause(tool: str, text: str) -> FailureCause:
    """The cause of a failed call from the start of its text: the arguments did not fit the tool (any tool), or for a
    web tool, what the web answered: not there, limiting, refusing, lost in transit, or something else."""
    if text.startswith(REJECTED_PREFIX):
        return "rejected_arguments"
    first: str = text.splitlines()[0] if text else ""
    if tool not in WEB_TOOLS:
        return "other"
    if "HTTP 404" in first or "could not be resolved" in first:
        return "not_found"
    if "HTTP 429" in first or "is limiting" in first or "no results and no empty-result notice" in first:
        return "throttled"
    if "HTTP 401" in first or "HTTP 403" in first:
        return "blocked"
    if "failed in transit" in first:
        return "transit"
    return "other"


def web_failures(samples: Sequence[ToolSample]) -> WebFailures:
    """The failed web calls among ``samples`` by cause; the ones refused for their arguments are not counted."""
    causes: Counter[FailureCause] = Counter(
        failure_cause(sample.tool, sample.text) for sample in samples if sample.tool in WEB_TOOLS and not sample.ok
    )
    return WebFailures(
        not_found=causes["not_found"],
        throttled=causes["throttled"],
        blocked=causes["blocked"],
        transit=causes["transit"],
        other=causes["other"],
    )


def rejected_arguments(samples: Sequence[ToolSample]) -> int:
    """How many calls were refused because their arguments did not fit the tool: a turn lost each."""
    return sum(
        1 for sample in samples if not sample.ok and failure_cause(sample.tool, sample.text) == "rejected_arguments"
    )


def compaction_stats(compactions: int, steps: int, time: TimeStats) -> CompactionStats:
    """The compactions against the steps and the model seconds of the same runs."""
    return CompactionStats(
        compactions=compactions,
        per_100_steps=None if steps == 0 else _PER_STEPS * compactions / steps,
        seconds=time.compaction_seconds,
        share=None if time.model_seconds == 0 else time.compaction_seconds / time.model_seconds,
    )


def delegation_stats(samples: Sequence[ToolSample]) -> DelegationStats:
    """The ``delegate`` calls among ``samples`` and the seconds they took in all."""
    mine: list[ToolSample] = [sample for sample in samples if sample.tool == "delegate"]
    return DelegationStats(runs=len(mine), seconds=sum(sample.seconds for sample in mine))


def nearest_rank(values: Sequence[float], share: float) -> float | None:
    """The smallest of ``values`` that at least ``share`` of them do not exceed; ``None`` for no values."""
    if not values:
        return None
    ordered: list[float] = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def time_stats(calls: Sequence[CallSample]) -> TimeStats:
    """Where the time of one model's runs went, from the calls they recorded."""
    steps: list[float] = [call.seconds for call in calls if call.purpose == "step" and call.answered]
    input_tokens: int = sum(call.input_tokens for call in calls if call.answered)
    cached_tokens: int = sum(call.cached_tokens for call in calls)
    answered_cached: int = sum(call.cached_tokens for call in calls if call.answered)
    # Every adapter counts cached tokens inside the input, so this is never negative; a negative one shows a broken
    # usage parser rather than being hidden.
    fresh: int = input_tokens - answered_cached
    return TimeStats(
        timed_runs=len({call.run_id for call in calls}),
        model_seconds=sum(call.seconds for call in calls),
        step_seconds_median=statistics.median(steps) if steps else None,
        step_seconds_p90=nearest_rank(steps, _SLOW_SHARE),
        compaction_seconds=sum(call.seconds for call in calls if call.purpose == "compaction"),
        side_call_seconds=sum(call.seconds for call in calls if call.purpose != "step"),
        cached_tokens=cached_tokens,
        cached_share=None if input_tokens == 0 else cached_tokens / input_tokens,
        fresh_tokens=fresh,
        weighted_tokens=fresh + CACHED_TOKEN_WEIGHT * answered_cached,
        cache_write_tokens=sum(call.cache_write_tokens for call in calls if call.answered),
    )


def act_stats(samples: Sequence[ActSample]) -> ActStats:
    """What some act calls did: their count, the single-action ones, the failed ones and the median call."""
    return ActStats(
        acts=len(samples),
        single=sum(1 for sample in samples if sample.steps == 1),
        failed=sum(1 for sample in samples if not sample.ok),
        seconds_median=statistics.median(sample.seconds for sample in samples) if samples else None,
    )


def step_bands(samples: Sequence[StepSample]) -> tuple[StepBand, ...]:
    """The slowdown curve: the median model-call seconds of the steps in each band, the empty bands left out."""
    bands: list[StepBand] = []
    for index, first in enumerate(_BAND_STARTS):
        last: int = 0 if index + 1 == len(_BAND_STARTS) else _BAND_STARTS[index + 1] - 1
        mine: list[float] = [
            sample.seconds for sample in samples if sample.step >= first and (last == 0 or sample.step <= last)
        ]
        tokens: list[int] = [
            sample.input_tokens
            for sample in samples
            if sample.input_tokens is not None and sample.step >= first and (last == 0 or sample.step <= last)
        ]
        if mine:
            bands.append(
                StepBand(
                    first=first,
                    last=last,
                    steps=len(mine),
                    seconds_median=statistics.median(mine),
                    tokens_median=None if not tokens else round(statistics.median(tokens)),
                )
            )
    return tuple(bands)


def site_stats(samples: Sequence[ActSample], outcomes: Mapping[str, SiteOutcomes]) -> tuple[SiteStats, ...]:
    """What the act calls did per site, the site with the most calls first (by name when the counts are equal), with
    how the runs that made them ended (``outcomes``, :func:`site_outcomes`); calls that named no site are left out."""
    sites: list[str] = list(dict.fromkeys(sample.site for sample in samples if sample.site != ""))
    found: list[SiteStats] = [
        SiteStats(
            site=site,
            acts=act_stats([sample for sample in samples if sample.site == site]),
            outcomes=outcomes.get(site, SiteOutcomes(runs=0, done=0)),
        )
        for site in sites
    ]
    return tuple(sorted(found, key=lambda entry: (-entry.acts.acts, entry.site)))


def _finished(runs: Sequence[tuple[object, ...]]) -> dict[str, tuple[bool, float]]:
    """Each finished run of ``runs`` (rows of ``_RUNS_SQL``) by its id: whether it ended done, and when it started."""
    return {str(run[6]): (run[1] == "done", _number(run[7], "created_at")) for run in runs if run[8] is not None}


def site_outcomes(
    runs: Sequence[tuple[object, ...]], run_acts: Sequence[tuple[object, ...]]
) -> dict[str, SiteOutcomes]:
    """Per site, the finished runs of ``runs`` that made an act call on it (``run_acts``, rows of ``_RUN_ACTS_SQL``)
    and how many of them ended done; a run still at work counts once it ends."""
    finished: dict[str, tuple[bool, float]] = _finished(runs)
    on: dict[str, set[str]] = {}
    for row in run_acts:
        if row[1] not in (None, "") and str(row[0]) in finished:
            on.setdefault(str(row[1]), set()).add(str(row[0]))
    return {
        site: SiteOutcomes(runs=len(ids), done=sum(1 for run_id in ids if finished[run_id][0]))
        for site, ids in on.items()
    }


def day_outcomes(runs: Sequence[tuple[object, ...]], run_acts: Sequence[tuple[object, ...]]) -> tuple[DayOutcomes, ...]:
    """Per day, the oldest first, the finished runs that started that day (in the Mac's zone) and made an act call on a
    site, and how many of them ended done."""
    finished: dict[str, tuple[bool, float]] = _finished(runs)
    acted: set[str] = {str(row[0]) for row in run_acts if row[1] not in (None, "") and str(row[0]) in finished}
    days: dict[str, list[bool]] = {}
    for run_id in acted:
        done, started = finished[run_id]
        days.setdefault(datetime.fromtimestamp(started).date().isoformat(), []).append(done)
    return tuple(DayOutcomes(day=day, runs=len(ends), done=sum(ends)) for day, ends in sorted(days.items()))


def tool_stats(samples: Sequence[ToolSample]) -> tuple[ToolStats, ...]:
    """What each tool cost, the one with the most seconds in all first (by name when the seconds are equal)."""
    names: list[str] = list(dict.fromkeys(sample.tool for sample in samples))
    found: list[ToolStats] = []
    for name in names:
        mine: list[ToolSample] = [sample for sample in samples if sample.tool == name]
        found.append(
            ToolStats(
                tool=name,
                calls=len(mine),
                failed=sum(1 for sample in mine if not sample.ok),
                seconds_total=sum(sample.seconds for sample in mine),
                seconds_median=statistics.median(sample.seconds for sample in mine),
                waited_s=sum(sample.waited_s for sample in mine),
            )
        )
    return tuple(sorted(found, key=lambda entry: (-entry.seconds_total, entry.tool)))


def _counts_by_model(events: list[tuple[object, ...]]) -> dict[str, _EventCounts]:
    return {
        str(row[0]): _EventCounts(
            tool_calls=int(str(row[1])),
            tool_errors=int(str(row[2])),
            invalid_arguments=int(str(row[3])),
            stalls=int(str(row[4])),
            compactions=int(str(row[5])),
        )
        for row in events
    }


def channel_stats(samples: Sequence[ToolSample]) -> tuple[ChannelStats, ...]:
    """What each channel's calls did, in the order of the channels; a channel with no call is left out."""
    found: list[ChannelStats] = []
    for channel in CHANNELS:
        mine: list[ToolSample] = [sample for sample in samples if channel_of(sample.tool) == channel]
        if mine:
            found.append(
                ChannelStats(
                    channel=channel,
                    calls=len(mine),
                    failed=sum(1 for sample in mine if not sample.ok),
                    seconds_total=sum(sample.seconds for sample in mine),
                )
            )
    return tuple(found)


def gui_share(channels: Sequence[ChannelStats]) -> float | None:
    """The share of the calls that went through a GUI (the browser, the desktop) among the calls that acted on the
    world (every channel but ``agent``); ``None`` without such a call."""
    acting: int = sum(entry.calls for entry in channels if entry.channel != "agent")
    if acting == 0:
        return None
    return sum(entry.calls for entry in channels if is_gui(entry.channel)) / acting


def _model_stats(
    model: str,
    runs: list[tuple[object, ...]],
    counts: _EventCounts,
    calls: Sequence[CallSample],
    tools: Sequence[ToolSample],
    acts: Sequence[ActSample],
    steps: Sequence[StepSample],
) -> ModelStats:
    """The numbers of the runs of ``model`` among the rows (every sample given is of its runs)."""
    endings: Counter[Ending] = Counter(
        classify_ending(
            _STATUS.validate_python(row[1]),
            str(row[2]),
            None if len(row) < 10 or row[9] is None else str(row[9]),
        )
        for row in runs
    )
    total_steps: int = sum(int(str(row[3])) for row in runs)
    time: TimeStats = time_stats(calls)
    return ModelStats(
        model=model,
        runs=len(runs),
        endings=tuple(
            EndingCount(ending=ending, runs=count)
            for ending, count in sorted(endings.items(), key=lambda item: (-item[1], _ENDING_ORDER[item[0]]))
        ),
        steps=total_steps,
        input_tokens=sum(int(str(row[4])) for row in runs),
        output_tokens=sum(int(str(row[5])) for row in runs),
        tool_calls=counts.tool_calls,
        tool_errors=counts.tool_errors,
        invalid_arguments=counts.invalid_arguments,
        rejected_arguments=rejected_arguments(tools),
        stalls=counts.stalls,
        compaction=compaction_stats(counts.compactions, total_steps, time),
        web=web_failures(tools),
        searches=search_counts(tools),
        delegation=delegation_stats(tools),
        time=time,
        acts=act_stats(acts),
        bands=step_bands(steps),
    )


_NO_EVENTS: _EventCounts = _EventCounts(tool_calls=0, tool_errors=0, invalid_arguments=0, stalls=0, compactions=0)


def note_scores(rows: list[tuple[object, ...]]) -> tuple[NoteScore, ...]:
    """The notes handed to the runs, the most handed first, then the most done; at most :data:`_NOTES_SHOWN`."""
    scores: list[NoteScore] = [
        NoteScore(memory_id=str(row[0]), handed=int(_number(row[1], "handed")), done=int(_number(row[2], "done")))
        for row in rows
    ]
    return tuple(sorted(scores, key=lambda score: (-score.handed, -score.done, score.memory_id))[:_NOTES_SHOWN])


class _RunOnHost(FrozenModel):
    run_id: str
    host: str
    acts: int
    seconds: float
    read_playbook: bool


def _runs_on_hosts(
    runs: list[tuple[object, ...]], run_acts: list[tuple[object, ...]], playbook_reads: list[tuple[object, ...]]
) -> list[_RunOnHost]:
    """Every finished run that acted on a site, with the site it acted on most, its act calls there and its seconds."""
    readers: set[str] = {str(row[0]) for row in playbook_reads}
    acts_of: dict[str, dict[str, int]] = {}
    for row in run_acts:
        if row[1] is None:
            continue
        acts_of.setdefault(str(row[0]), {})[str(row[1])] = int(_number(row[2], "acts"))
    found: list[_RunOnHost] = []
    for run in runs:
        run_id: str = str(run[6])
        sites: dict[str, int] = acts_of.get(run_id, {})
        if not sites or run[8] is None:
            continue
        host: str = max(sites, key=lambda site: (sites[site], site))
        found.append(
            _RunOnHost(
                run_id=run_id,
                host=host,
                acts=sites[host],
                seconds=_number(run[8], "finished_at") - _number(run[7], "created_at"),
                read_playbook=run_id in readers,
            )
        )
    return found


def _group(members: list[_RunOnHost]) -> RunGroup:
    count: int = len(members)
    return RunGroup(
        runs=count,
        acts_per_run=sum(member.acts for member in members) / count,
        seconds_per_run=sum(member.seconds for member in members) / count,
    )


def playbook_comparisons(
    runs: list[tuple[object, ...]], run_acts: list[tuple[object, ...]], playbook_reads: list[tuple[object, ...]]
) -> tuple[PlaybookComparison, ...]:
    """Per host with runs of both kinds, the runs that read its playbook against the ones that did not; the host
    with the most reading runs first."""
    on_hosts: list[_RunOnHost] = _runs_on_hosts(runs, run_acts, playbook_reads)
    hosts: list[str] = sorted({member.host for member in on_hosts})
    comparisons: list[PlaybookComparison] = []
    for host in hosts:
        read: list[_RunOnHost] = [m for m in on_hosts if m.host == host and m.read_playbook]
        unread: list[_RunOnHost] = [m for m in on_hosts if m.host == host and not m.read_playbook]
        if read and unread:
            comparisons.append(PlaybookComparison(host=host, read=_group(read), unread=_group(unread)))
    return tuple(sorted(comparisons, key=lambda comparison: (-comparison.read.runs, comparison.host)))


def learning_stats(rows: _Rows) -> LearningStats:
    return LearningStats(
        runs_handed_notes=rows.runs_handed,
        notes=note_scores(rows.uses),
        runs_reading_playbooks=len(rows.playbook_reads),
        comparisons=playbook_comparisons(rows.runs, rows.run_acts, rows.playbook_reads),
    )


def _statistics(rows: _Rows) -> RunStatistics:
    runs: list[tuple[object, ...]] = rows.runs
    counts: dict[str, _EventCounts] = _counts_by_model(rows.events)
    calls: list[CallSample] = _call_samples(rows.calls)
    tools: list[ToolSample] = _tool_samples(rows.tools)
    acts: list[ActSample] = _act_samples(rows.acts)
    steps: list[StepSample] = _step_samples(rows.steps)
    models: list[str] = list(dict.fromkeys(str(row[0]) for row in runs))
    stats: list[ModelStats] = [
        _model_stats(
            model,
            [row for row in runs if row[0] == model],
            counts.get(model, _NO_EVENTS),
            [call for call in calls if call.model == model],
            [sample for sample in tools if sample.model == model],
            [sample for sample in acts if sample.model == model],
            [sample for sample in steps if sample.model == model],
        )
        for model in models
    ]
    return RunStatistics(
        models=tuple(sorted(stats, key=lambda entry: entry.runs, reverse=True)),
        tools=tool_stats(tools),
        sites=site_stats(acts, site_outcomes(runs, rows.run_acts)),
        days=day_outcomes(runs, rows.run_acts),
        channels=channel_stats(tools),
        learning=learning_stats(rows),
    )


# What waits and will not move on by itself (the code review's O3-O6), read from the store as it is: a run at work is
# one of these statuses.
_AT_WORK: str = ", ".join(f"'{status}'" for status in sorted(WORKING_STATUSES))
_SWITCHED_ON_SCHEDULES_SQL: str = "SELECT id, name FROM schedules WHERE enabled = 1"
_STALE_SCHEDULES_SQL: str = (
    "SELECT COUNT(*) FROM schedules s WHERE s.last_status IN ('starting', 'running') AND NOT EXISTS"
    f" (SELECT 1 FROM runs r WHERE r.thread_id = s.thread_id AND r.status IN ({_AT_WORK}))"
)
_STALLED_QUEUES_SQL: str = (
    "SELECT COUNT(DISTINCT q.thread_id) FROM queued_messages q"
    " WHERE NOT EXISTS (SELECT 1 FROM queue_holds h WHERE h.thread_id = q.thread_id)"
    f" AND NOT EXISTS (SELECT 1 FROM runs r WHERE r.thread_id = q.thread_id AND r.status IN ({_AT_WORK}))"
)
_HELD_QUEUES_SQL: str = (
    "SELECT COUNT(DISTINCT q.thread_id) FROM queued_messages q JOIN queue_holds h ON h.thread_id = q.thread_id"
)


class StuckWork(FrozenModel):
    """What waits and will not move on by itself (the code review's O3-O6), as the store has it: the switched-on
    schedules by id with their names (for the failures of :mod:`dotagent.scheduler.failures`), the schedules marked as
    starting or running a run with no run of theirs at work, the chats whose queue holds messages with no run at work
    and no hold, which nothing moves on, and the chats whose queue waits for the owner to resume it."""

    schedules: dict[str, str]
    stale_schedules: int
    stalled_queues: int
    held_queues: int


class ChatSpend(FrozenModel):
    """What the runs of the chats of one title spent in a window (item 881): a goal started again in a new chat has
    its title, so its chats are counted together. ``thread_id`` is the newest of them."""

    thread_id: str
    title: str
    chats: int
    runs: int
    failed: int
    tokens: int
    # When the newest of its runs was created (item 883): a goal still at it, or one left alone.
    newest: float = 0.0
    # Its chats that a schedule did not open (item 883): a schedule opens a chat of its title at each firing, which no
    # one started again.
    opened: int = 0

    @property
    def retried(self) -> bool:
        """Started again in other chats with runs that failed twice or more: a goal tried again and again that may be
        getting nowhere, which one chat of the owner's own, long and busy, is not, nor a schedule's firings (items 881
        and 883)."""
        return self.opened >= RETRIED_CHATS and self.failed >= RETRIED_FAILURES


class TokenSpend(FrozenModel):
    """Where a window's tokens went (item 881): all of them, and the chats that spent the most, the costliest first.
    On the owner's Mac one goal (a hiring CTF whose flag was never found) took 64 million of 604 million tokens in a
    week, over four chats and eight runs, and nothing said so."""

    total: int
    chats: tuple[ChatSpend, ...]


# How many chats and failed runs make a goal one started again and failing (items 881 and 883).
RETRIED_CHATS: int = 2
RETRIED_FAILURES: int = 2

# The chats a title joins into one goal (the pre-push review of item 881): the owner's own, whose title is a goal of
# three words or more. Two chats both titled "selam", or two watcher chats about mails of one subject, are not one goal
# started again; the chats of a schedule, a watcher, Dot's own initiative and its notices each stand alone.
_OWN_TITLE: str = (
    "COALESCE(t.source, '') NOT IN ('schedule', 'watcher', 'initiative', 'notice')"
    " AND LENGTH(TRIM(t.title)) - LENGTH(REPLACE(TRIM(t.title), ' ', '')) >= 2"
)
_SPEND_GROUPS: str = (
    "SELECT MAX(r.thread_id), COALESCE(t.title, ''), COUNT(DISTINCT r.thread_id), COUNT(*),"
    " SUM(r.status = 'failed') AS failed, SUM(r.input_tokens + r.output_tokens) AS spent, MAX(r.created_at),"
    " COUNT(DISTINCT CASE WHEN COALESCE(t.source, '') != 'schedule' THEN r.thread_id END) AS opened FROM runs r"
    " LEFT JOIN threads t ON t.id = r.thread_id WHERE r.created_at >= ?"
    f" GROUP BY CASE WHEN {_OWN_TITLE} THEN t.title ELSE r.thread_id END"
)
SPEND_SQL: str = f"{_SPEND_GROUPS} ORDER BY spent DESC LIMIT ?"
# The goals that are :attr:`ChatSpend.retried`, however few tokens they spent (the review of item 883).
RETRIED_SQL: str = f"{_SPEND_GROUPS} HAVING opened >= ? AND failed >= ? ORDER BY spent DESC LIMIT ?"


def chat_spend(row: Sequence[object]) -> ChatSpend:
    """A row of :data:`SPEND_SQL` as a :class:`ChatSpend`."""
    return ChatSpend(
        thread_id=str(row[0]),
        title=str(row[1]),
        chats=int(str(row[2])),
        runs=int(str(row[3])),
        failed=int(str(row[4] or 0)),
        tokens=int(str(row[5] or 0)),
        newest=float(str(row[6] or 0.0)),
        opened=int(str(row[7] or 0)),
    )


def collect_spend(database: Path, since: float, limit: int) -> TokenSpend:
    """:class:`TokenSpend` of the runs created since ``since``, the ``limit`` costliest chats, read on a read-only
    connection. Blocking."""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            total: tuple[object, ...] = connection.execute(
                f"SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM {_ALL_RUNS} WHERE created_at >= ?",
                (since,),
            ).fetchone()
            rows = connection.execute(SPEND_SQL, (since, limit)).fetchall()
    except sqlite3.Error as error:
        raise StoreError("the store could not be read", {"database": str(database), "error": str(error)}) from error
    return TokenSpend(
        total=int(str(total[0])),
        chats=tuple(chat_spend(row) for row in rows),
    )


def _count_of(connection: sqlite3.Connection, sql: str) -> int:
    row: tuple[object, ...] = connection.execute(sql).fetchone()
    return int(str(row[0]))


def collect_stuck(database: Path) -> StuckWork:
    """:class:`StuckWork`, read on a read-only connection, so a running daemon is not disturbed. Blocking."""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            return StuckWork(
                schedules={str(row[0]): str(row[1]) for row in connection.execute(_SWITCHED_ON_SCHEDULES_SQL)},
                stale_schedules=_count_of(connection, _STALE_SCHEDULES_SQL),
                stalled_queues=_count_of(connection, _STALLED_QUEUES_SQL),
                held_queues=_count_of(connection, _HELD_QUEUES_SQL),
            )
    except sqlite3.Error as error:
        raise StoreError("the store could not be read", {"database": str(database), "error": str(error)}) from error


def read_context_parts(database: Path, since: float, limit: int) -> list[str]:
    """The ``context_parts`` events of the newest ``limit`` runs since ``since`` (item 735), their data as stored, read
    on a read-only connection. Blocking."""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            rows = connection.execute(
                "SELECT data FROM events WHERE kind = 'context_parts' AND ts >= ? ORDER BY id DESC LIMIT ?",
                (since, limit),
            ).fetchall()
    except sqlite3.Error as error:
        raise StoreError("the store could not be read", {"database": str(database), "error": str(error)}) from error
    return [str(row[0]) for row in rows]


def read_kv(database: Path, key: str) -> str | None:
    """The value the store keeps under ``key`` (a record Dot keeps in its kv table), read on a read-only
    connection, or ``None``. Blocking."""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            row: tuple[object, ...] | None = connection.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error as error:
        raise StoreError("the store could not be read", {"database": str(database), "error": str(error)}) from error
    return None if row is None else str(row[0])


def collect_statistics(database: Path, since: float) -> RunStatistics:
    """Per model and per tool, what the runs created since ``since`` did. The database is opened read-only, so a
    running daemon is not disturbed, and no text of a run is read beyond the first line of a failed tool result, where
    its cause is. Blocking."""
    return _statistics(_read_rows(database, _SINCE_SCOPE, since))


def collect_run_costs(database: Path, run_id: str, now: float) -> RunCosts:
    """What the run ``run_id`` cost and where it went, read the same way; its minutes run to its end, or to ``now``
    while it works. Blocking."""
    rows: _Rows = _read_rows(database, _RUN_SCOPE, run_id)
    if not rows.runs:
        raise StoreError("there is no such run", {"database": str(database), "run_id": run_id})
    run: tuple[object, ...] = rows.runs[0]
    created_at: float = _number(run[7], "created_at")
    finished_at: float = now if run[8] is None else _number(run[8], "finished_at")
    statistics_of_run: RunStatistics = _statistics(rows)
    tools: list[ToolSample] = _tool_samples(rows.tools)
    seen: list[PlanWindowSeen] = _read_windows(database, _RUN_WINDOW_SQL, (run_id,))
    cache: CacheReport | None = read_cache_report(database, run_id)
    return RunCosts(
        run_id=str(run[6]),
        status=_STATUS.validate_python(run[1]),
        minutes=max(0.0, finished_at - created_at) / 60,
        stats=statistics_of_run.models[0],
        tool_seconds=sum(sample.seconds for sample in tools),
        waited_s=sum(sample.waited_s for sample in tools),
        tools=statistics_of_run.tools,
        plan_window=seen[0] if seen else None,
        cache=cache,
    )


# The step calls of one run that answered, in order: when each ended, its seconds and its tokens (item 1742).
_RUN_STEPS_SQL: str = (
    "SELECT ts, json_extract(data, '$.seconds'), json_extract(data, '$.input_tokens'),"
    " json_extract(data, '$.cached_tokens'), COALESCE(json_extract(data, '$.cache_write_tokens'), 0) FROM events"
    " WHERE run_id = ? AND kind = ? AND json_extract(data, '$.purpose') = 'step'"
    " AND json_extract(data, '$.error') IS NULL AND json_extract(data, '$.input_tokens') > 0 ORDER BY id"
)
# The moments of a run that change what a later call sends: a tool group turned on, a compaction.
_RUN_MARKS_SQL: str = (
    "SELECT kind, ts FROM events WHERE run_id = ? AND kind IN ('tool_groups', 'compacted') ORDER BY id"
)
# The parts a run recorded at its first step.
_RUN_PARTS_SQL: str = "SELECT data FROM events WHERE run_id = ? AND kind = 'context_parts' ORDER BY id LIMIT 1"
# The newest run of the same chat before a run that made a call: the run and the moment of its last call.
_PREVIOUS_RUN_SQL: str = (
    "SELECT r.id, MAX(e.ts) FROM runs AS r JOIN events AS e ON e.run_id = r.id AND e.kind = ?"
    " WHERE r.thread_id = ? AND r.created_at < ? GROUP BY r.id ORDER BY r.created_at DESC LIMIT 1"
)


def _parts_of(connection: sqlite3.Connection, run_id: str) -> ContextParts | None:
    row: tuple[object, ...] | None = connection.execute(_RUN_PARTS_SQL, (run_id,)).fetchone()
    return None if row is None else ContextParts.model_validate_json(str(row[0]))


def read_cache_report(database: Path, run_id: str) -> CacheReport | None:
    """What the provider's cache did for the run ``run_id`` and why its cold steps were cold (item 1742), from the
    calls, the marks and the parts it recorded and the chat's previous run's; ``None`` for a run with no measured
    step. Read-only. Blocking."""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            steps: list[tuple[object, ...]] = connection.execute(_RUN_STEPS_SQL, (run_id, CALL_EVENT)).fetchall()
            if not steps:
                return None
            marks: list[tuple[object, ...]] = connection.execute(_RUN_MARKS_SQL, (run_id,)).fetchall()
            run: tuple[object, ...] | None = connection.execute(
                "SELECT thread_id, created_at FROM runs WHERE id = ?", (run_id,)
            ).fetchone()
            previous: tuple[object, ...] | None = (
                None
                if run is None
                else connection.execute(
                    _PREVIOUS_RUN_SQL, (CALL_EVENT, str(run[0]), _number(run[1], "created_at"))
                ).fetchone()
            )
            parts: ContextParts | None = _parts_of(connection, run_id)
            before: ContextParts | None = None if previous is None else _parts_of(connection, str(previous[0]))
    except (sqlite3.Error, ValueError) as error:
        raise StoreError(
            "the cache report could not be read", {"database": str(database), "run_id": run_id, "error": str(error)}
        ) from error
    calls: list[StepCall] = [
        StepCall(
            ts=_number(row[0], "ts"),
            seconds=_number(row[1], "seconds"),
            input_tokens=int(_number(row[2], "input_tokens")),
            cached_tokens=int(_number(row[3], "cached_tokens")),
            cache_write_tokens=int(_number(row[4], "cache_write_tokens")),
        )
        for row in steps
    ]
    moments: list[Mark] = [
        Mark(kind="tool_group" if row[0] == "tool_groups" else "compaction", ts=_number(row[1], "ts")) for row in marks
    ]
    started: float = calls[0].ts - calls[0].seconds
    gap: float | None = None if previous is None else max(0.0, started - _number(previous[1], "ts"))
    return cache_report(calls, moments, parts, before, gap)


# The window of the Claude plan the newest step of one run recorded (item 1403): its kind, status, share used and reset,
# and when the step was taken. A step of a run that did not run on the plan records none.
_RUN_WINDOW_SQL: str = (
    "SELECT json_extract(data, '$.plan_window.kind'), json_extract(data, '$.plan_window.status'),"
    " json_extract(data, '$.plan_window.utilization'), json_extract(data, '$.plan_window.resets_at'), ts FROM events"
    " WHERE kind = 'assistant' AND run_id = ? AND json_extract(data, '$.plan_window.kind') IS NOT NULL"
    " ORDER BY ts DESC, id DESC LIMIT 1"
)
# A step's window kind as the index ``events_plan_window`` holds it (item 4257): a query uses the index only when it
# says the same words. Data that is no JSON has no window, and stops neither the store's opening nor an insert. The
# ``+`` keeps ``events_kind_ts`` out: under statistics the store has outgrown the planner takes it and reads every step.
_WINDOW_KIND: str = "CASE WHEN json_valid(data) THEN json_extract(data, '$.plan_window.kind') END"
_WINDOW_STEPS: str = f"+kind = 'assistant' AND {_WINDOW_KIND} IS NOT NULL"
PLAN_WINDOW_INDEX: str = (
    f"CREATE INDEX IF NOT EXISTS events_plan_window ON events({_WINDOW_KIND}, ts) WHERE {_WINDOW_STEPS}"
)
# The newest window of each kind that any step since a time recorded, the newest first: the step of the latest moment
# of each kind, however many steps came between (a kind that only older steps saw is still there). ``seen`` goes through
# the index from one kind to the next, so that the steps of a kind are not read to find the one after it. The steps are
# found first (``MATERIALIZED``) and then read by their ids: joined at once, the planner may look for them row by row.
_NEWEST_WINDOWS_SQL: str = (
    "WITH RECURSIVE seen(window_kind) AS ("
    f"SELECT MIN({_WINDOW_KIND}) FROM events WHERE {_WINDOW_STEPS}"
    f" UNION ALL SELECT (SELECT MIN({_WINDOW_KIND}) FROM events WHERE {_WINDOW_STEPS}"
    f" AND {_WINDOW_KIND} > seen.window_kind) FROM seen WHERE seen.window_kind IS NOT NULL),"
    " newest(id) AS MATERIALIZED ("
    f"SELECT (SELECT id FROM events WHERE {_WINDOW_STEPS} AND {_WINDOW_KIND} = seen.window_kind AND ts >= ?"
    " ORDER BY ts DESC, id DESC LIMIT 1) FROM seen)"
    " SELECT json_extract(e.data, '$.plan_window.kind'), json_extract(e.data, '$.plan_window.status'),"
    " json_extract(e.data, '$.plan_window.utilization'), json_extract(e.data, '$.plan_window.resets_at'), e.ts"
    " FROM newest CROSS JOIN events AS e NOT INDEXED ON e.id = newest.id"
    " ORDER BY e.ts DESC, e.id DESC"
)


def _optional_number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _read_windows(database: Path, sql: str, values: tuple[object, ...]) -> list[PlanWindowSeen]:
    """The windows ``sql`` (:data:`_RUN_WINDOW_SQL` or :data:`_NEWEST_WINDOWS_SQL`) selects with ``values``, in the
    order it gives them. Blocking."""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            rows = connection.execute(sql, values).fetchall()
    except sqlite3.Error as error:
        raise StoreError(
            "the plan's windows could not be read", {"database": str(database), "error": str(error)}
        ) from error
    return [
        PlanWindowSeen(
            kind=str(row[0]),
            status=str(row[1] or ""),
            utilization=_optional_number(row[2]),
            resets_at=_optional_number(row[3]),
            seen_at=float(row[4]),
        )
        for row in rows
    ]


def newest_plan_windows(database: Path, since: float) -> tuple[PlanWindowSeen, ...]:
    """The newest window of each kind of the Claude plan that any step since ``since`` recorded, the newest first, read
    on a read-only connection (item 1954: the review plan reads how much of the five-hour window is used). Blocking."""
    newest: dict[str, PlanWindowSeen] = {}
    for window in _read_windows(database, _NEWEST_WINDOWS_SQL, (since,)):
        newest.setdefault(window.kind, window)
    return tuple(sorted(newest.values(), key=lambda window: -window.seen_at))


# One row per local day of the runs created since a time: how many, their steps, tokens and wall time (to now for a run
# at work). The day is the run's start in the local time zone of the process, as the day of the owner's clock.
_USAGE_SQL: str = (
    "SELECT date(created_at, 'unixepoch', 'localtime') AS day, COUNT(*), COALESCE(SUM(steps), 0),"
    " COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0),"
    f" COALESCE(SUM(COALESCE(finished_at, ?) - created_at), 0) FROM {_ALL_RUNS} WHERE created_at >= ? GROUP BY day"
)


# The runs that used the most tokens since a moment, the most first (item 1731); a deleted chat's runs are gone.
_TOP_RUNS_SQL: str = (
    "SELECT id, thread_id, substr(goal, 1, ?), source, model, status, steps, input_tokens + output_tokens AS tokens,"
    " created_at FROM runs WHERE created_at >= ? ORDER BY tokens DESC LIMIT ?"
)
# How many of them the usage lists, and how much of each one's goal.
TOP_RUNS: int = 5
_TOP_GOAL_CHARS: int = 80


def local_day_start(now: float, days_back: int) -> float:
    """The start of the local day ``days_back`` days before the day of ``now``, in epoch seconds."""
    today = datetime.fromtimestamp(now).date()
    return datetime.combine(today - timedelta(days=days_back), time.min).timestamp()


def collect_usage(database: Path, days: int, now: float) -> Usage:
    """What the runs created in the last ``days`` local days (today and the ``days - 1`` before it) used, one
    :class:`UsageDay` for each, and the plan's windows the steps of the period recorded, read on a read-only connection.
    A run counts on the day it was created. Blocking."""
    since: float = local_day_start(now, days - 1)
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            rows = connection.execute(_USAGE_SQL, (now, since)).fetchall()
            top = connection.execute(_TOP_RUNS_SQL, (_TOP_GOAL_CHARS, since, TOP_RUNS)).fetchall()
    except sqlite3.Error as error:
        raise StoreError("the usage could not be read", {"database": str(database), "error": str(error)}) from error
    used: dict[str, tuple[object, ...]] = {str(row[0]): row for row in rows}
    today = datetime.fromtimestamp(now).date()
    listed: list[UsageDay] = []
    for back in range(days - 1, -1, -1):
        day: str = (today - timedelta(days=back)).isoformat()
        row: tuple[object, ...] | None = used.get(day)
        listed.append(
            UsageDay(day=day, runs=0, steps=0, input_tokens=0, output_tokens=0, minutes=0.0)
            if row is None
            else UsageDay(
                day=day,
                runs=int(str(row[1])),
                steps=int(str(row[2])),
                input_tokens=int(str(row[3])),
                output_tokens=int(str(row[4])),
                minutes=max(0.0, float(str(row[5]))) / 60,
            )
        )
    newest: dict[str, PlanWindowSeen] = {}
    for window in _read_windows(database, _NEWEST_WINDOWS_SQL, (since,)):
        newest.setdefault(window.kind, window)
    return Usage(
        days=tuple(listed),
        windows=tuple(sorted(newest.values(), key=lambda window: -window.seen_at)),
        top_runs=tuple(
            TopRun(
                run_id=str(row[0]),
                thread_id=str(row[1]),
                goal=" ".join(str(row[2]).split()),
                source=str(row[3]),
                model=str(row[4]),
                status=str(row[5]),
                steps=int(str(row[6])),
                tokens=int(str(row[7])),
                created_at=float(str(row[8])),
            )
            for row in top
        ),
    )
