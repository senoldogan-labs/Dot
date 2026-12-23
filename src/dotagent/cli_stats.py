"""``dotx stats``: numbers about the runs that really happened, per model: how they ended, what they cost, how often a
tool call failed and where the time went; and per tool, what its calls cost. The database is only read."""

import asyncio
import sys
import time
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from dotagent.agent.cache_report import CacheReport
from dotagent.agent.context_parts import ContextParts, tokens_of
from dotagent.cli_commands import Command, StatsCommand, StatsCompletionCommand, StatsFailuresCommand
from dotagent.core.errors import InvalidValueError
from dotagent.core.paths import db_path, log_dir
from dotagent.scheduler.failures import SCHEDULE_FAILURES_KEY, FiringFailure, FiringFailures, parse_failures
from dotagent.store.completion import CompletionReport, CompletionSlice, read_completion
from dotagent.store.endings import ENDING_LABELS
from dotagent.store.failures import Count, FailureReport, RunEnd, failure_report, read_run_ends
from dotagent.store.stats import (
    CACHED_TOKEN_WEIGHT,
    ActStats,
    ChannelStats,
    CompactionStats,
    DayOutcomes,
    LearningStats,
    ModelStats,
    RunCosts,
    RunStatistics,
    SearchCount,
    SiteStats,
    StepBand,
    StuckWork,
    TimeStats,
    TokenSpend,
    ToolStats,
    WebFailures,
    collect_run_costs,
    collect_spend,
    collect_statistics,
    collect_stuck,
    gui_share,
    read_context_parts,
    read_kv,
)
from dotagent.store.stats_sizes import PromptSizes, collect_prompt_sizes

_DAY_S: float = 86400.0
# The tools listed: the ones whose calls took the most seconds in all.
_TOOLS_SHOWN: int = 15
# Read before a line is parsed: most lines of ``dotx.log`` are other events.
_CLI_COMMAND_EVENT: str = '"cli_command_ran"'


def _count(count: int) -> str:
    return (
        f"{count / 1_000_000:.1f} M"
        if count >= 1_000_000
        else f"{count / 1000:.1f} k"
        if count >= 10_000
        else str(count)
    )


def _percent(part: int, whole: int) -> str:
    return "-" if whole == 0 else f"{round(100 * part / whole)} %"


def _per(total: int, count: int) -> str:
    return "-" if count == 0 else _count(round(total / count))


def render_model(stats: ModelStats) -> list[str]:
    endings: str = ", ".join(f"{ENDING_LABELS[entry.ending]} {entry.runs}" for entry in stats.endings)
    return [
        f"{stats.model}: {stats.runs} runs",
        f"  how they ended: {endings}",
        f"  steps {stats.steps} ({_per(stats.steps, stats.runs)} a run), input tokens {_count(stats.input_tokens)} "
        f"({_per(stats.input_tokens, stats.steps)} a step), output tokens {_count(stats.output_tokens)}",
        f"  tools: {stats.tool_calls} calls, {stats.tool_errors} failed "
        f"({_percent(stats.tool_errors, stats.tool_calls)}), "
        f"{stats.invalid_arguments} with arguments that were not valid JSON, {stats.rejected_arguments} refused for "
        "arguments that did not fit (a turn lost each)",
        f"  stalls {stats.stalls}, compactions {_compaction(stats.compaction)}",
        f"  web failures: {_web(stats.web)}",
        f"  searches answered: {_searches(stats.searches)}",
        f"  delegated runs {stats.delegation.runs}, waited {_seconds(stats.delegation.seconds)} s for them",
        f"  acts: {_acts(stats.acts)}",
        f"  step model call and input tokens by step number: {_bands(stats.bands)}",
    ]


def _compaction(compaction: CompactionStats) -> str:
    """The compactions in one line: how many, per 100 steps, their seconds and their share of the model time."""
    per: str = "-" if compaction.per_100_steps is None else f"{compaction.per_100_steps:.1f}"
    return (
        f"{compaction.compactions} ({per} per 100 steps, {_seconds(compaction.seconds)} s, "
        f"{_share(compaction.share)} of the model time)"
    )


def _searches(searches: Sequence[SearchCount]) -> str:
    return "none" if not searches else ", ".join(f"{entry.engine} {entry.searches}" for entry in searches)


def _web(web: WebFailures) -> str:
    return (
        f"not found {web.not_found}, throttled {web.throttled}, blocked {web.blocked}, in transit {web.transit}, "
        f"other {web.other}"
    )


def _seconds(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def _share(value: float | None) -> str:
    return "-" if value is None else f"{round(100 * value)} %"


class CliCommandLine(BaseModel):
    """What ``dotx stats`` reads of a ``cli_command_ran`` line of ``dotx.log`` (item 2620), the others left."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    event: Literal["cli_command_ran"]
    timestamp: datetime
    command: str


def read_cli_command_counts(log_file: Path, start: float, end: float) -> Counter[str]:
    """How many times each ``dotx`` command ran from ``start`` to ``end``, by the ``cli_command_ran`` lines of
    ``log_file`` and of its one rotated file (``<name>.1``), which is not there until the log first fills. A line
    that names the event but does not validate is skipped: the log is written by several processes at once and its
    last line may be cut short."""
    counts: Counter[str] = Counter()
    for path in (log_file.with_name(f"{log_file.name}.1"), log_file):
        if not path.exists():
            continue
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if _CLI_COMMAND_EVENT not in line:
                    continue
                try:
                    entry: CliCommandLine = CliCommandLine.model_validate_json(line)
                except ValidationError:
                    continue
                if start <= entry.timestamp.timestamp() < end:
                    counts[entry.command] += 1
    return counts


def render_cli_command_counts(counts: Counter[str], days: int) -> list[str]:
    """The lines of ``dotx stats`` that count the commands run, the most used first."""
    lines: list[str] = ["", f"Commands run in the last {days} days:"]
    if not counts:
        return [*lines, "  none"]
    lines.extend(
        f"  {count:5}  {command}" for command, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    )
    return lines


def _acts(acts: ActStats) -> str:
    """The act calls in one line: how many, the single-action share, the failed share and the median call."""
    if acts.acts == 0:
        return "none counted"
    return (
        f"{acts.acts} calls, {_percent(acts.single, acts.acts)} with one step, {_percent(acts.failed, acts.acts)} "
        f"failed, median {_seconds(acts.seconds_median)} s"
    )


def _bands(bands: Sequence[StepBand]) -> str:
    """The slowdown curve in one line: the median seconds of a step's model call and, when the steps recorded them,
    the median input tokens it sent, per band of step numbers."""
    if not bands:
        return "no timed steps"
    return ", ".join(
        f"{band.first}-{band.last if band.last else ''} {_seconds(band.seconds_median)} s"
        f"{'' if band.tokens_median is None else f' / {_count(band.tokens_median)} tokens'} ({band.steps})"
        for band in bands
    )


def render_time(stats: Sequence[ModelStats]) -> list[str]:
    """The time table: per model, where the seconds of its runs went, from the model calls they recorded. A model none
    of whose runs recorded a call has no row; the note under the table counts its runs."""
    width: int = max(len("model"), *(len(entry.model) for entry in stats))
    header: str = (
        f"  {'model':<{width}}  {'timed runs':>10}  {'model s':>9}  {'step median s':>13}  {'step p90 s':>10}  "
        f"{'compaction s':>12}  {'side calls s':>12}  {'cached tokens':>13}  {'cached':>6}  {'fresh tokens':>12}  "
        f"{'weighted*':>9}"
    )
    timed: list[ModelStats] = [entry for entry in stats if entry.time.timed_runs > 0]
    rows: list[str] = []
    for entry in timed:
        time: TimeStats = entry.time
        rows.append(
            f"  {entry.model:<{width}}  {f'{time.timed_runs} of {entry.runs}':>10}  {_seconds(time.model_seconds):>9}  "
            f"{_seconds(time.step_seconds_median):>13}  {_seconds(time.step_seconds_p90):>10}  "
            f"{_seconds(time.compaction_seconds):>12}  {_seconds(time.side_call_seconds):>12}  "
            f"{_count(time.cached_tokens):>13}  {_share(time.cached_share):>6}  {_count(time.fresh_tokens):>12}  "
            f"{_count(round(time.weighted_tokens)):>9}"
        )
    untimed: int = sum(entry.runs - entry.time.timed_runs for entry in stats)
    note: list[str] = (
        [
            f"  {untimed} runs recorded no model calls (they ran before calls were timed, or their chats were deleted"
            " and the ledger keeps no calls) and are left out of this table."
        ]
        if untimed
        else []
    )
    weight: list[str] = [
        f"  * weighted: fresh input plus cached input at {CACHED_TOKEN_WEIGHT:g} of a fresh token (assumed, not read "
        "from a bill); judge a change of the context by it, not by the raw input."
    ]
    return [
        "Time, from the model calls the runs recorded (side calls: every call but a step):",
        header,
        *rows,
        *note,
        *(weight if timed else []),
    ]


def render_tools(tools: Sequence[ToolStats]) -> list[str]:
    """The tools table: the tools whose calls took the most seconds, with the part spent waiting at the gate."""
    shown: Sequence[ToolStats] = tools[:_TOOLS_SHOWN]
    width: int = max((len("tool"), *(len(entry.tool) for entry in shown)))
    header: str = (
        f"  {'tool':<{width}}  {'calls':>6}  {'failed':>6}  {'seconds':>9}  {'median s':>8}  {'at the gate s':>13}"
    )
    rows: list[str] = [
        f"  {entry.tool:<{width}}  {entry.calls:>6}  {entry.failed:>6}  {_seconds(entry.seconds_total):>9}  "
        f"{_seconds(entry.seconds_median):>8}  {_seconds(entry.waited_s):>13}"
        for entry in shown
    ]
    return [
        f"Tools, the {len(shown)} with the most seconds (at the gate: waiting for an approval or a review):",
        header,
        *rows,
    ]


def render_tool_health(tools: Sequence[ToolStats]) -> list[str]:
    """Every tool by failure rate: one failure in twenty is healthy, one in three is not."""
    if not tools:
        return ["Tool health: no tool call recorded."]
    ordered: list[ToolStats] = sorted(
        tools,
        key=lambda entry: (
            -(entry.failed / entry.calls if entry.calls else 0.0),
            -entry.failed,
            -entry.calls,
            entry.tool,
        ),
    )
    width: int = max(len("tool"), *(len(entry.tool) for entry in ordered))
    header: str = f"  {'tool':<{width}}  {'calls':>6}  {'failed':>6}  {'fail %':>7}  {'median s':>8}"
    rows: list[str] = [
        f"  {entry.tool:<{width}}  {entry.calls:>6}  {entry.failed:>6}  "
        f"{_percent(entry.failed, entry.calls):>7}  {_seconds(entry.seconds_median):>8}"
        for entry in ordered
    ]
    return ["Tool health, the highest failure rate first (failed / calls):", header, *rows]


def render_channels(channels: Sequence[ChannelStats]) -> list[str]:
    """The channels table: how many calls went through a command, an API, the web, the browser, the desktop or the
    run's own tools, and the share of the acting calls that went through a GUI (the cheapest channel first, item 27)."""
    if not channels:
        return ["Channels: no tool call recorded."]
    width: int = max(len("channel"), *(len(entry.channel) for entry in channels))
    header: str = f"  {'channel':<{width}}  {'calls':>6}  {'failed':>6}  {'seconds':>9}"
    rows: list[str] = [
        f"  {entry.channel:<{width}}  {entry.calls:>6}  {entry.failed:>6}  {_seconds(entry.seconds_total):>9}"
        for entry in channels
    ]
    share: float | None = gui_share(channels)
    gui: str = "no acting call" if share is None else f"{share * 100:.0f}% of the acting calls went through a GUI"
    return [f"Channels (the browser and the desktop are the GUI; {gui}):", header, *rows]


def render_sites(sites: Sequence[SiteStats]) -> list[str]:
    """The sites table: per page host or application, what the act calls on it did and how the runs that made them
    ended, the busiest first."""
    if not sites:
        return ["Sites: no act call named a site (the browser and desktop act calls record one since item 22)."]
    width: int = max(len("site"), *(len(entry.site) for entry in sites))
    header: str = (
        f"  {'site':<{width}}  {'acts':>6}  {'one step':>8}  {'failed':>6}  {'median s':>8}  {'runs':>5}  {'done':>5}"
    )
    rows: list[str] = [
        f"  {entry.site:<{width}}  {entry.acts.acts:>6}  {_percent(entry.acts.single, entry.acts.acts):>8}  "
        f"{_percent(entry.acts.failed, entry.acts.acts):>6}  {_seconds(entry.acts.seconds_median):>8}  "
        f"{entry.outcomes.runs:>5}  {_percent(entry.outcomes.done, entry.outcomes.runs):>5}"
        for entry in sites
    ]
    return [
        "Sites, from the browser and desktop act calls (one step: a round trip spent on a single action; runs: the "
        "finished runs that acted there, done: the share of them that ended done):",
        header,
        *rows,
    ]


def render_days(days: Sequence[DayOutcomes]) -> list[str]:
    """The trend of the browser and desktop work (item 308): per day, the finished runs that acted on a site and the
    share of them that ended done."""
    if not days:
        return ["By day: no finished run acted on a site."]
    return [
        "By day, the finished runs that acted on a site (the day each started):",
        *(f"  {entry.day}  {entry.runs:>4} runs  {_percent(entry.done, entry.runs):>5} done" for entry in days),
    ]


def render_learning(learning: LearningStats) -> list[str]:
    """What the runs were handed: the notes with how the runs handed them ended, the playbooks and, per host, the runs
    that read one against the ones that did not."""
    lines: list[str] = [
        "Learning",
        f"  notes handed to {learning.runs_handed_notes} runs"
        + (
            "; " + ", ".join(f"{score.memory_id} to {score.handed} ({score.done} done)" for score in learning.notes)
            if learning.notes
            else ""
        ),
        f"  playbooks: read by {learning.runs_reading_playbooks} runs",
    ]
    for comparison in learning.comparisons:
        lines.append(
            f"  {comparison.host}: with its playbook {comparison.read.runs} runs, "
            f"{comparison.read.acts_per_run:.1f} acts and {comparison.read.seconds_per_run:.0f} s a run; "
            f"without {comparison.unread.runs} runs, {comparison.unread.acts_per_run:.1f} acts and "
            f"{comparison.unread.seconds_per_run:.0f} s a run"
        )
    return lines


def render_stats(stats: RunStatistics, days: int, by: Literal["model", "site", "tool", "all"]) -> list[str]:
    if not stats.models:
        return [f"No runs in the last {days} days."]
    runs: int = sum(entry.runs for entry in stats.models)
    lines: list[str] = [f"{runs} runs in the last {days} days.", ""]
    if by == "tool":
        return [*lines, *render_tool_health(stats.tools)]
    if by != "site":
        for entry in stats.models:
            lines.extend([*render_model(entry), ""])
        lines.extend(render_time(stats.models))
        if stats.tools:
            lines.extend(["", *render_tools(stats.tools)])
        lines.extend(["", *render_channels(stats.channels)])
    if by != "model":
        lines.extend(["", *render_sites(stats.sites)] if by == "all" else render_sites(stats.sites))
        lines.extend(["", *render_days(stats.days)])
    if by != "site":
        lines.extend(["", *render_learning(stats.learning)])
    return lines


_FIRST_CAUSES: dict[str, str] = {
    "warm": "its first step found the prompt in the cache",
    "new_chat": "its first step was cold: a chat with no earlier call",
    "prefix_changed": "its first step was cold: the prompt changed from the chat's last run",
    "after_pause": "its first step was cold after a pause longer than the provider keeps a cache",
    "unexplained": "its first step was cold with the same prompt a few minutes after the last call",
}
_COLD_CAUSES: dict[str, str] = {
    "tool_group": "a tool group turned on",
    "compaction": "a compaction",
    "other": "no mark",
}


def render_cache(report: CacheReport) -> list[str]:
    """What the provider's cache did for one run (item 1742): the share of its input read from it, what was written to
    it, why its first step was cold if it was, and the later steps that met a cold cache."""
    written: str = f", {_count(report.cache_write_tokens)} written" if report.cache_write_tokens else ""
    lines: list[str] = [
        f"Prompt cache: {_share(report.share)} of {_count(report.input_tokens)} input tokens read from it{written}; "
        f"{_FIRST_CAUSES[report.first_cause]}"
        + ("" if report.gap_s is None else f" (last call of the chat {report.gap_s / 60:.1f} min before)"),
    ]
    if report.changed:
        lines.append(f"  changed from the chat's last run: {', '.join(report.changed)}")
    lines.extend(
        f"  step {step.step}: {_count(step.uncached_tokens)} tokens at full price after {_COLD_CAUSES[step.cause]}"
        for step in report.cold_steps
    )
    return lines


def render_run_costs(costs: RunCosts) -> list[str]:
    """What one run cost and where it went: its minutes, its model's numbers, its tools' seconds and its tools."""
    stats: ModelStats = costs.stats
    head: list[str] = [
        f"Run {costs.run_id} ({costs.status}) on {stats.model}: {costs.minutes:.1f} min, {stats.steps} steps, "
        f"input tokens {_count(stats.input_tokens)} ({_per(stats.input_tokens, stats.steps)} a step), "
        f"output tokens {_count(stats.output_tokens)}",
        f"  tool calls took {_seconds(costs.tool_seconds)} s, of which {_seconds(costs.waited_s)} s at the gate",
    ]
    cache: list[str] = [] if costs.cache is None else ["", *render_cache(costs.cache)]
    return [*head, *render_model(stats)[3:], "", *render_time([stats]), *cache, "", *render_tools(costs.tools)]


async def cmd_stats(command: StatsCommand) -> int:
    if command.run is not None:
        costs: RunCosts = await asyncio.to_thread(collect_run_costs, db_path(), command.run, time.time())
        sys.stdout.write("\n".join(render_run_costs(costs)) + "\n")
        return 0
    now: float = time.time()
    since: float = now - command.days * _DAY_S
    stats: RunStatistics = await asyncio.to_thread(collect_statistics, db_path(), since)
    lines: list[str] = render_stats(stats, command.days, command.by)
    if command.by in ("model", "all"):
        context: list[str] = await asyncio.to_thread(read_context_parts, db_path(), since, _CONTEXT_RUNS)
        lines.extend(render_context(context))
        lines.extend(render_prompt_sizes(await asyncio.to_thread(collect_prompt_sizes, db_path(), since)))
        spend: TokenSpend = await asyncio.to_thread(collect_spend, db_path(), since, _COSTLIEST)
        lines.extend(render_spend(spend))
        stuck: StuckWork = await asyncio.to_thread(collect_stuck, db_path())
        failing: str | None = await asyncio.to_thread(read_kv, db_path(), SCHEDULE_FAILURES_KEY)
        lines.extend(render_stuck(stuck, parse_failures(failing)))
    # Last, apart from the runs: what ``dotx`` itself was used for (item 2620).
    command_counts: Counter[str] = await asyncio.to_thread(read_cli_command_counts, log_dir() / "dotx.log", since, now)
    lines.extend(render_cli_command_counts(command_counts, command.days))
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


# How many of the costliest goals ``dotx stats`` names (item 881); one :attr:`ChatSpend.retried` is marked to look at.
_COSTLIEST: int = 5
_TITLE_CHARS: int = 60


def render_spend(spend: TokenSpend) -> list[str]:
    """Where the window's tokens went (item 881): the costliest goals (the chats of one title), each with its share,
    its tokens, its chats, its runs and how many failed; one started again in other chats whose runs failed twice or
    more is marked to look at."""
    if spend.total <= 0 or not spend.chats:
        return []
    lines: list[str] = ["", f"Where the tokens went ({_count(spend.total)} in all), the costliest goals:"]
    for chat in spend.chats:
        share: float = chat.tokens / spend.total
        title: str = chat.title if len(chat.title) <= _TITLE_CHARS else chat.title[: _TITLE_CHARS - 1] + "…"
        mark: str = "  <- started again and failing: look whether it gets anywhere" if chat.retried else ""
        chats: str = "" if chat.chats == 1 else f"{chat.chats} chats, "
        lines.append(
            f"  {share:4.0%}  {_count(chat.tokens)}  {chats}{chat.runs} runs, {chat.failed} failed  "
            f"{title or chat.thread_id} ({chat.thread_id}){mark}"
        )
    return lines


def _measured(count: int | None) -> str:
    return "-" if count is None else _count(count)


def render_prompt_sizes(sizes: Sequence[PromptSizes]) -> list[str]:
    """How large the steps' prompts were by model (item 3654): the bytes sent, Dot's estimate and the provider's count,
    how the two compare, the cached share and the calls refused as longer than the window."""
    if not sizes:
        return []
    width: int = max(len("model"), *(len(entry.model) for entry in sizes))
    rows: list[str] = []
    for entry in sizes:
        spread: str = (
            "-"
            if entry.counted_share is None or entry.share_lowest is None or entry.share_highest is None
            else f"{entry.counted_share:.2f} ({entry.share_lowest:.2f} to {entry.share_highest:.2f})"
        )
        rows.append(
            f"  {entry.model:<{width}}  {entry.calls:>6}  {_measured(entry.bytes_median):>8}  "
            f"{_measured(entry.estimated_median):>9}  {_measured(entry.counted_median):>8}  {spread:>21}  "
            f"{_share(entry.cached_share):>6}  {entry.over_window:>8}"
        )
    return [
        "",
        "Prompt size of the steps by model, medians (counted/estimated: the provider's tokens for each Dot estimated,",
        "with the lowest and the highest call; too long: calls refused as longer than the model's window):",
        f"  {'model':<{width}}  {'calls':>6}  {'bytes':>8}  {'estimated':>9}  {'counted':>8}  "
        f"{'counted/estimated':>21}  {'cached':>6}  {'too long':>8}",
        *rows,
    ]


# The runs whose first step ``dotx stats`` reads for what it carries (item 735), and how many of its largest parts each
# line names.
_CONTEXT_RUNS: int = 200
_PARTS_NAMED: int = 5


def _median(values: list[int]) -> int:
    ordered: list[int] = sorted(values)
    return ordered[len(ordered) // 2] if ordered else 0


def _largest(parts: list[dict[str, int]], count: int) -> str:
    """The ``count`` largest parts by their median over ``parts``, in tokens; a part missing from a run counts 0."""
    names: set[str] = {name for each in parts for name in each}
    medians: dict[str, int] = {name: _median([each.get(name, 0) for each in parts]) for name in names}
    top: list[tuple[str, int]] = sorted(medians.items(), key=lambda item: -item[1])[:count]
    return ", ".join(f"{name} {tokens_of(chars):,}" for name, chars in top if chars > 0)


def render_context(raw: list[str]) -> list[str]:
    """What the first step of the newest runs carried to their model (item 735), as medians in Dot's estimate of
    tokens: in all, the system prompt and its largest sections, the tools' schemas and their largest groups, and the
    conversation before the first step."""
    if not raw:
        return ["", "What a run's first step carries: nothing recorded yet."]
    parts: list[ContextParts] = [ContextParts.model_validate_json(each) for each in raw]
    system: int = _median([sum(each.system.values()) for each in parts])
    tools: int = _median([sum(each.tools.values()) for each in parts])
    history: int = _median([sum(each.history.values()) for each in parts])
    return [
        "",
        f"What a run's first step carries (median of the newest {len(parts)} runs, estimated tokens):",
        f"  in all {_median([each.tokens for each in parts]):,}",
        f"  system prompt {tokens_of(system):,}: {_largest([each.system for each in parts], _PARTS_NAMED)}",
        f"  tools {tokens_of(tools):,} ({_median([each.tools_offered for each in parts])} offered): "
        f"{_largest([each.tools for each in parts], _PARTS_NAMED)}",
        f"  the conversation {tokens_of(history):,}",
    ]


def _when(at: float) -> str:
    return datetime.fromtimestamp(at).astimezone().strftime("%Y-%m-%d %H:%M")


def render_stuck(stuck: StuckWork, failures: FiringFailures) -> list[str]:
    """What waits and will not move on by itself (the code review's O3-O6), counted: the switched-on schedules whose
    firings fail (:mod:`dotagent.scheduler.failures`), each with how many in a row and the last error; the schedules
    marked as running a run none of theirs is at work on; and the chats
    whose queued messages nothing moves on. The chats whose queue waits for the owner are counted apart: they wait for
    a resume, not for a fix."""
    failing: list[tuple[str, FiringFailure]] = [
        (stuck.schedules[schedule_id], failure)
        for schedule_id, failure in failures.schedules.items()
        if schedule_id in stuck.schedules
    ]
    parts: dict[str, int] = {
        "failing schedules": len(failing),
        "schedules marked running with no run at work": stuck.stale_schedules,
        "chat queues nothing moves on": stuck.stalled_queues,
    }
    said: str = ", ".join(f"{what}: {number}" for what, number in parts.items() if number)
    lines: list[str] = [f"  stuck: {sum(parts.values())}" + (f" ({said})" if said else "")]
    lines.extend(
        f"    {name}: {failure.failures_in_row} firings failed in a row, the last {_when(failure.last_failure_at)}: "
        f"{failure.last_error}"
        for name, failure in failing
    )
    if stuck.held_queues:
        lines.append(f"  chat queues held until you resume them: {stuck.held_queues}")
    return lines


# How many lines each ranked list of ``dotx stats failures`` shows.
_FAILURE_LINES: int = 12


def _ending_label(ending: str) -> str:
    return next((text for known, text in ENDING_LABELS.items() if known == ending), ending)


def _ranked(title: str, counts: Sequence[Count], whole: int) -> list[str]:
    if not counts:
        return []
    shown: list[str] = [f"  {count.runs:5}  {_percent(count.runs, whole):>5}  {count.label}" for count in counts]
    more: int = len(counts) - _FAILURE_LINES
    return ["", title, *shown[:_FAILURE_LINES], *([f"  ... and {more} more"] if more > 0 else [])]


def render_failures(report: FailureReport, days: int) -> list[str]:
    """What ``dotx stats failures`` prints (item 2612): how the window's runs ended by source, by model and by their
    last tool, what the runs that ended not verified left open, and the goal check's notes."""
    if report.runs == 0:
        return [f"No run ended in the last {days} days."]
    lines: list[str] = [
        f"{report.runs} runs ended in the last {days} days: {report.done} done ({_percent(report.done, report.runs)}), "
        f"{report.failed} failed, {report.cancelled} cancelled.",
        "",
        "By source (done, then how the runs that did not end done ended):",
    ]
    for source in report.sources:
        lines.append(f"  {source.source or '(none)'}: {source.runs} runs, {_percent(source.done, source.runs)} done")
        lines.extend(f"      {count.runs:4}  {_ending_label(count.label)}" for count in source.endings)
    lines.extend(["", "By model (runs: done / failed / cancelled):"])
    lines.extend(
        f"  {model.runs:5}  {model.done} / {model.failed} / {model.cancelled}  {model.model}" for model in report.models
    )
    lines.extend(_ranked("The last tool a failed run called:", report.last_tools, report.failed))
    lines.extend(_ranked("Acts left open in the runs that ended not verified (tool: what no later call did):",
                         report.open_acts, sum(count.runs for count in report.open_acts)))  # fmt: skip
    lines.extend(_ranked("The goal check's note, by its first words:", report.check_notes,
                         sum(count.runs for count in report.check_notes)))  # fmt: skip
    return lines


def _completion_slices(title: str, slices: Sequence[CompletionSlice]) -> list[str]:
    if not slices:
        return []
    return [f"  {title}:"] + [
        f"    {slice_.label}: {slice_.done} of {slice_.started} done ({_percent(slice_.done, slice_.started)})"
        for slice_ in slices
    ]


def render_completion(report: CompletionReport) -> list[str]:
    """What ``dotx stats completion`` prints (item 3253): each week's completion rate, oldest first, whole and by
    provider and by schedule; the newest week is the seven days up to now, still filling."""
    lines: list[str] = ["Weekly completion rate: runs done over runs started, oldest week first."]
    for week in report.weeks:
        day: str = datetime.fromtimestamp(week.starts_at).date().isoformat()
        if week.started == 0:
            lines.append(f"Week from {day}: no run started.")
            continue
        lines.append(f"Week from {day}: {week.done} of {week.started} done ({_percent(week.done, week.started)}).")
        lines.extend(_completion_slices("By provider", week.providers))
        lines.extend(_completion_slices("By schedule", week.schedules))
    return lines


async def cmd_stats_completion(command: StatsCompletionCommand) -> int:
    report: CompletionReport = await asyncio.to_thread(read_completion, db_path(), time.time(), command.weeks)
    sys.stdout.write("\n".join(render_completion(report)) + "\n")
    return 0


async def cmd_stats_failures(command: StatsFailuresCommand) -> int:
    since: float = time.time() - command.days * _DAY_S
    ends: tuple[RunEnd, ...] = await asyncio.to_thread(read_run_ends, db_path(), since)
    sys.stdout.write("\n".join(render_failures(failure_report(ends), command.days)) + "\n")
    return 0


async def dispatch(command: Command) -> int:
    """Carry out one of this module's commands."""
    match command:
        case StatsCommand():
            return await cmd_stats(command)
        case StatsFailuresCommand():
            return await cmd_stats_failures(command)
        case StatsCompletionCommand():
            return await cmd_stats_completion(command)
        case _:
            raise InvalidValueError("not a command of this module", {"name": command.name})
