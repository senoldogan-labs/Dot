"""The results file and the table of the timing harness (item 3031).

The file is JSON lines: one ``info`` line for where the run was made (machine, OS, model, commit), a ``sample`` line for
every sample (a failed one too: nothing is dropped), and a ``not_run`` line for every task that was not played with the
reason. The table is made from the file alone, so a number in it can be traced to its lines. Pure but for reading and
writing the file."""

import json
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import JsonValue

from dotagent.core.types import FrozenModel
from dotagent.evals.perf.split import FIRM_SAMPLES, Sample, Stat, stat_of
from dotagent.evals.perf.types import GROUPS, Group, Surface

SURFACES: tuple[Surface, ...] = ("browser", "mac")


class RunInfo(FrozenModel):
    """Where and how a run of the harness was made, so that every number can be traced to a machine, an OS, a model and
    a commit. ``offline`` is true when the model was a stand-in that plays each task's reference (no model wait)."""

    started_at: str
    machine: str
    os: str
    python: str
    cpus: int
    model: str
    offline: bool
    commit: str
    browser: str
    approvals: str
    samples_per_task: int


class NotRun(FrozenModel):
    """Tasks that were not played, and why."""

    surface: Surface
    tasks: tuple[str, ...]
    reason: str


def append(path: Path, kind: str, record: FrozenModel) -> None:
    """Add one line to the results file."""
    line: dict[str, JsonValue] = {"kind": kind, **record.model_dump(mode="json")}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + "\n")


class Results(FrozenModel):
    infos: tuple[RunInfo, ...]
    samples: tuple[Sample, ...]
    not_run: tuple[NotRun, ...]


def read(path: Path) -> Results:
    """Everything in a results file."""
    infos: list[RunInfo] = []
    samples: list[Sample] = []
    skipped: list[NotRun] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        data: dict[str, JsonValue] = json.loads(line)
        kind: JsonValue = data.pop("kind", None)
        if kind == "info":
            infos.append(RunInfo.model_validate(data))
        elif kind == "sample":
            samples.append(Sample.model_validate(data))
        elif kind == "not_run":
            skipped.append(NotRun.model_validate(data))
        else:
            raise ValueError(f"an unknown line of a results file: {kind!r}")
    return Results(infos=tuple(infos), samples=tuple(samples), not_run=tuple(skipped))


def _seconds(stat: Stat, *, percentile: bool = False) -> str:
    value: float | None = stat.p95 if percentile else stat.median
    if value is None or (percentile and not stat.firm):
        return "-"
    return f"{value:.2f}"


def _times(samples: Sequence[Sample], pick: Callable[[Sample], float | None]) -> Stat:
    return stat_of([value for sample in samples if (value := pick(sample)) is not None])


def _row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    return [_row(header), _row(["---"] * len(header)), *(_row(row) for row in rows)]


def _of(samples: Sequence[Sample], surface: Surface, group: Group | None = None) -> list[Sample]:
    return [s for s in samples if s.surface == surface and (group is None or s.group == group)]


def times_table(samples: Sequence[Sample]) -> list[str]:
    """Time to the first useful result and to the verified finish, by surface and group."""
    rows: list[list[str]] = []
    for surface in SURFACES:
        for group in GROUPS:
            mine: list[Sample] = _of(samples, surface, group)
            if not mine:
                continue
            first: Stat = _times(mine, lambda s: s.first_useful_s)
            done: Stat = _times(mine, lambda s: s.verified_finish_s)
            rows.append(
                [
                    surface,
                    group,
                    str(len({s.task_id for s in mine})),
                    str(len(mine)),
                    f"{sum(s.passed for s in mine)}/{len(mine)}",
                    f"{_seconds(first)} (n={first.n})",
                    _seconds(first, percentile=True),
                    f"{_seconds(done)} (n={done.n})",
                    _seconds(done, percentile=True),
                ]
            )
    header: list[str] = ["surface", "group", "tasks", "runs", "verified", "first useful s, median", "p95"]
    return _table([*header, "verified finish s, median", "p95"], rows)


def _median(samples: Sequence[Sample], pick: Callable[[Sample], float]) -> str:
    stat: Stat = stat_of([pick(sample) for sample in samples])
    return "-" if stat.median is None else f"{stat.median:.2f}"


def split_table(samples: Sequence[Sample]) -> list[str]:
    """Where the wall time went, as medians over the runs of each surface and group."""
    rows: list[list[str]] = []
    for surface in SURFACES:
        for group in GROUPS:
            mine: list[Sample] = _of(samples, surface, group)
            if not mine:
                continue
            rows.append(
                [
                    surface,
                    group,
                    str(len(mine)),
                    _median(mine, lambda s: s.wall_s),
                    _median(mine, lambda s: s.split.model_s),
                    _median(mine, lambda s: s.split.tool_s),
                    _median(mine, lambda s: s.split.approval_s),
                    _median(mine, lambda s: s.split.around_s),
                    _median(mine, lambda s: s.split.other_s),
                ]
            )
    header: list[str] = ["surface", "group", "runs", "wall s", "model wait s", "tool s", "approval s"]
    return _table([*header, "around a call s", "loop and other s"], rows)


def counts_table(samples: Sequence[Sample]) -> list[str]:
    """Turns, tokens, cost and the counts of what went wrong, as medians per run and totals over the runs."""
    rows: list[list[str]] = []
    for surface in SURFACES:
        for group in GROUPS:
            mine: list[Sample] = _of(samples, surface, group)
            if not mine:
                continue
            cost: list[float] = [s.cost_usd for s in mine if s.cost_usd is not None]
            rows.append(
                [
                    surface,
                    group,
                    str(len(mine)),
                    _median(mine, lambda s: float(s.counts.turns)),
                    _median(mine, lambda s: float(s.counts.input_tokens + s.counts.output_tokens)),
                    f"{sum(cost):.4f}" if cost else "not priced",
                    str(sum(s.counts.wrong_targets for s in mine)),
                    str(sum(s.counts.duplicate_calls for s in mine)),
                    str(sum(s.duplicate_effects for s in mine)),
                    str(sum(s.counts.interventions for s in mine)),
                ]
            )
    header: list[str] = ["surface", "group", "runs", "turns, median", "tokens, median", "cost USD, total"]
    return _table([*header, "wrong targets", "duplicate calls", "duplicate effects", "interventions"], rows)


def tools_table(samples: Sequence[Sample]) -> list[str]:
    """Which tool the tool time went to, over every run: each tool's calls, its seconds in all, its share of the tool
    time, and the median and 95th percentile of one call (a percentile of fewer than 20 calls is `-`)."""
    calls: dict[str, list[float]] = {}
    for sample in samples:
        for name, per_call in sample.tools.items():
            calls.setdefault(name, []).extend(per_call)
    total: float = sum(sum(seconds) for seconds in calls.values())
    rows: list[list[str]] = []
    for name, seconds in sorted(calls.items(), key=lambda item: -sum(item[1])):
        stat: Stat = stat_of(seconds)
        share: str = "-" if total == 0 else f"{sum(seconds) / total:.0%}"
        rows.append(
            [name, str(len(seconds)), f"{sum(seconds):.2f}", share, _seconds(stat), _seconds(stat, percentile=True)]
        )
    return _table(
        ["tool", "calls", "seconds in all", "share of tool time", "per call, median s", "per call, p95 s"], rows
    )


def tasks_table(samples: Sequence[Sample]) -> list[str]:
    """Every task that was played: its runs, its passes and its median verified finish."""
    rows: list[list[str]] = []
    for task_id in sorted({s.task_id for s in samples}):
        mine: list[Sample] = [s for s in samples if s.task_id == task_id]
        done: Stat = _times(mine, lambda s: s.verified_finish_s)
        rows.append(
            [task_id, mine[0].group, str(len(mine)), str(sum(s.passed for s in mine)), f"{_seconds(done)} (n={done.n})"]
        )
    return _table(["task", "group", "runs", "passed", "verified finish s, median"], rows)


def failures_list(samples: Sequence[Sample]) -> list[str]:
    """Every run that did not pass, with its reason: failed runs are part of the results."""
    failed: list[Sample] = [s for s in samples if not s.passed]
    if not failed:
        return ["No run failed."]
    return [f"- {s.task_id} run {s.attempt} ({s.group}, {s.status}, cut: {s.cut}): {s.failure}" for s in failed]


def sources_lines(results: Results) -> list[str]:
    """Where the numbers came from."""
    return [
        f"- {info.started_at}: {info.machine}, {info.os}, Python {info.python}, {info.cpus} CPUs, {info.browser}; "
        f"model: {'an offline stand-in that plays the reference (no model service)' if info.offline else info.model}; "
        f"commit {info.commit}; approvals {info.approvals}; {info.samples_per_task} runs per task."
        for info in results.infos
    ]


def render(results: Results) -> str:
    """The whole table, as Markdown."""
    samples: tuple[Sample, ...] = results.samples
    lines: list[str] = ["Sources:", *sources_lines(results), ""]
    lines += ["Time to the first useful result and to the verified finish (seconds):", ""]
    lines += [*times_table(samples), ""]
    lines += [f"A 95th percentile is shown only for {FIRM_SAMPLES} or more runs; below that it is `-`.", ""]
    lines += ["Where the wall time went (median seconds per run):", "", *split_table(samples), ""]
    lines += ["Turns, tokens, cost and what went wrong:", "", *counts_table(samples), ""]
    lines += ["Where the tool time went, by tool (all runs):", "", *tools_table(samples), ""]
    lines += ["Per task:", "", *tasks_table(samples), ""]
    lines += ["Failed runs (all of them):", "", *failures_list(samples), ""]
    lines += ["Not run:", ""]
    lines += [f"- {n.surface} {', '.join(n.tasks)}: {n.reason}" for n in results.not_run] or ["- nothing"]
    return "\n".join(lines) + "\n"
