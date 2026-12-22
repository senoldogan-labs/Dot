"""Merge a pull request whose checks passed, unless `main` moved under the same lines since they ran (item 945).

`main` does not require a pull request to be up to date before its merge (item 944): a merge no longer sends every
other open one back to run its checks again. What that costs is two pull requests that each pass alone and break
`main` together. Most such breaks are where both changed the same place; this script merges at once when `main` has
moved since the pull request's checks began under none of its files, or in one of them but nowhere near its lines
(:data:`NEAR`), and otherwise brings the branch up to `main` (`gh pr update-branch`) and stops, so that the checks run
again on what the merge would make. A pull request's checks
are the gate, the selected iPhone compile and the selected macOS smoke tests (item 3485).
What a break across files that neither shares, or that only a whole suite shows, leaves to the merge shows after it, in
`main`'s own runs of the gate (Linux smoke, the unit tests and the macOS jobs the push's files can affect; item 2714)
and of ios.yml (`engine` and `build`), and in the night's whole runs of the three workflows (item 2723). The issue "main
is red on macOS" says so (item 1899).

The two UI workflows on GitHub hold a merge as the gate does (the owner's decision of 2026-12-09, replacing the
night-only rule of 2026-12-06): the latest run of each of ios.yml and smoke-macos.yml for the pull request's head
(:func:`ui_refusal`) must have completed and succeeded. A workflow starts for every pull request and runs its macOS jobs
for the files its selection names (scripts/ui_ci.py), so a pull request that touches no iPhone or macOS-facing file has
a run that is one Linux job, and a docs-only one is not held. browser.yml is not one of them: it runs at night and by
hand, and no browser test runs before a merge, as the next paragraphs say. A run that is still going, red or cancelled
refuses the merge; so does a head with no run of a workflow its files can reach (:func:`ui_ci.touches`; a head with none
of them needs none, as a pull request pushed before this rule has no run). A red job is fixed, or a flaky test goes to
`tests/quarantine.toml` (scripts/quarantine.py); a draft or a fork's pull request runs no macOS job and is not merged by
this script (a fork's is never this automation's).

A file both changed sends the branch back only when their edits stand within :data:`NEAR` lines of each other
(item 3812). On 2026-12-21 and 22 the whole-file rule sent pull requests back 84 times for 75 merges, one of them seven
times in 75 minutes: most phone work edits the same few large files (`ChatScreen.swift`, the fixtures, the string
catalogue), each far from the others' lines, and every return ran the Mac jobs again. Edits far apart in one file break
each other no more often than edits in two files, which never sent a branch back. The lines are read off the merge Git
would make (`git merge-tree`); a merge Git cannot make, a binary file and the files whose numbers sum the whole of Dot
(:data:`WHOLE_FILE`) count as before.

Markdown no test reads does not count as a shared file (item 1863). Nearly every pull request writes
`roadmap/INDEX.md` and a page under `docs/`, so each merge sent every other pull request back to run its 20 to 30
minutes of checks again. `roadmap/INDEX.md` never counts: the gate's item-records check fails a stale one, and the rows
two pull requests add at the same place conflict, which makes the second unmergeable rather than wrong. The two
ratchets' baselines, `scripts/complexity_baseline.tsv` and `scripts/function_size_baseline.json`, never count either
(item 3254): on 2026-12-17, 30 of 54 open pull requests edited the first, each at the lines of its own functions, and
every merge sent the other 29 back to run their checks again, macOS included (33 updates against 17 merges that
morning). Two edits at the same place conflict, and `gh pr merge` refuses the second; two that merge cleanly leave a
baseline that still holds, and `main`'s push runs both ratchets on the merge, so a bad combination shows at once. The
prompt surface's fixtures, `tool_budget.json` and `docs/limits.md` still count. Any other
Markdown file counts when a test names it: its file name, quoted, in a file under `tests/` of `main` or of the pull
request's head (`tests/unit/test_css_tokens.py` reads `docs/daemon.md` as `"daemon.md"`), so a test added tomorrow
counts without a list to keep. The items' records (`roadmap/<n>.md`, `changes/<n>.md`, which a test may name by number)
and every `SKILL.md` (Dot reads them) always count; neither is a file two pull requests share in practice. A file under
`docs/` that is not Markdown (a schema a test loads) is code. One check reads every file,
`tests/unit/test_own_words.py`, and its names are found within a line: two edits that merge cleanly cannot make a match
neither made but by splitting a name over the line between them, which `main`'s own run catches.

The checks' run is the latest of `gate.yml` for the pull request's head; the commits `main` took since are those its
log, first parent, dates from :data:`MARGIN` before that run was made (a merge's commit is dated when it is merged).
When it was made, not when it began: a run started again (`gh run rerun`) begins anew but checks the same merge of the
pull request into `main` that its first attempt made. And a margin before it: GitHub makes that merge when the push's
event fires and the run some time after, seconds or, with the runners all busy, minutes; a merge into `main` in
between was not checked. The margin errs one way only, toward bringing a branch up to `main` that did not need it.
A commit of `main` the head holds was checked, whatever its date: it never counts (item 3821), and a head that holds
`main` as it is now is merged (item 1078). Until 2026-12-22 the margin counted those too, so a branch just brought up
to `main` for a merge was sent back by that same merge as soon as `main` moved again.

A pull request that changes only prose has a run of the gate to wait for too, since the gate starts for every pull
request and its `prose` job skips the heavy work and reports `ci` for a change that is prose alone: it is merged once
that run passed, as any other is.

The pull request has to be one this automation opened. Its opener is read from GitHub and must be the account `gh`
is signed in as. A pull request anyone else opened is left alone, one that only changes docs included: looking like
docs is not a reason to update its branch or to merge it.

Nothing is merged while main's gate is red (item 2100; only the gate blocks since the owner's decision of 2026-12-06):
a red `main` is fixed before anything else is merged. `main`'s state is read as `scripts/main_macos_green.py` reads it
(:func:`main_macos_green.red_now`): its newest commit's run of the gate, and while that is still to come the issue
"main is red on macOS". A red night (ios.yml, browser.yml, smoke-macos.yml) holds no merge, only the owner's deploy
(scripts/main_macos_green.py check); it keeps its own fix item. The one pull request that goes in over a red gate is the
one that says it fixes it, with a line of its body `Fixes-main-red: <run id>` (or the run's link) naming a run that is
red now; one that names an older red, or none, waits. A `main` whose state cannot be read is not merged over either.

A pull request whose gate run skipped its `checks` job (format, lint, types, the unit tests) merges only while it is
prose alone (scripts/prose_ci.py) or still takes the fast lane for a fix of a red main (scripts/fast_lane.py: a run it
names red now, its `Local-checks:` line, fewer than 200 lines, no closed path), both read again here: a lane the gate
granted at the push does not outlive the red it fixed.

No browser test runs before a merge (item 3190, the owner's decision of 2026-12-17, which ends the Mac's run of
item 3040). The phone is Dot's only surface now, and the web interface and the Mac app take no new work; the run of the
browser tests a change could reach took 27 minutes on the Mac for a pull request that changed one Mac file, at a load
average of 32, and refused it on tests that were red on `main`. The whole browser suite still runs every night on
GitHub (browser.yml), and a red night opens its fix item, as the iPhone's and the smoke tests' nights do. The iPhone
build and the smoke tests on macOS keep holding the merge (ios.yml, smoke-macos.yml, above).

A successful workflow is not evidence that a selected job ran (item 3089). The selected desktop and engine
jobs in the gate and the selected iPhone build must have their own successful conclusions. A smoke
run can legitimately select zero files on its hosted impact map; if the smoke job did not run, only that result
from its own succeeded selector suffices for a change that can reach the suite.

Before the merge deletes the head branch, every open pull request based on that branch is moved to `main`
(item 3274): a branch deleted through the API closes the pull requests based on it instead of retargeting them, so
a stacked pull request that cannot be moved refuses the merge.

Usage: uv run python scripts/merge_pr.py <number> <rebase|squash>
Exit 0: merged. Exit 2: brought up to main, run it again once its checks pass. Exit 1: it cannot be merged as it stands.
"""

import importlib.util
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType

_METHODS: tuple[str, ...] = ("rebase", "squash")
# How long before its run was made the merge a pull request's checks run on may have been made.
MARGIN: timedelta = timedelta(minutes=15)
# The gate's job a pull request that is prose alone, or takes the fast lane, skips.
CHECKS_JOB: str = "checks"
# How many lines apart two edits of one file must stand to be merged without checking them together (item 3812).
NEAR: int = 10
# Files of totals over the whole of Dot: two edits anywhere in them can each be right and wrong together.
WHOLE_FILE: tuple[str, ...] = ("tests/fixtures/prompt_surface/", "tests/fixtures/tool_budget.json", "docs/limits.md")


def _sibling(name: str) -> ModuleType:
    """The script ``name`` beside this one, loaded by its path, as this one is run by its path and tests load it so."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    if spec is None or spec.loader is None:
        raise ImportError(f"scripts/{name}.py cannot be loaded")
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


main_macos_green: ModuleType = _sibling("main_macos_green")
fast_lane: ModuleType = _sibling("fast_lane")
prose_ci: ModuleType = _sibling("prose_ci")
ui_ci: ModuleType = _sibling("ui_ci")


@dataclass(frozen=True)
class GateRun:
    """The latest run of the gate for a pull request's head: its id, when it was made (its first attempt), its status
    and conclusion."""

    run_id: int
    created_at: str
    status: str
    conclusion: str


@dataclass(frozen=True)
class UiRun:
    """The latest run of one of the UI workflows (:data:`ui_ci.UI_WORKFLOWS`) for a pull request's head."""

    workflow: str
    run_id: int
    status: str
    conclusion: str
    url: str
    created_at: str


@dataclass(frozen=True)
class NativeJob:
    """One job record from the deciding workflow run, including a job that was skipped."""

    name: str
    status: str
    conclusion: str | None
    job_id: int


class MergeRefused(Exception):
    """The pull request cannot be merged as it stands; the message says why and what to do."""


def shared_files(changed: list[str], moved: list[str]) -> list[str]:
    """The files the pull request changes that `main` changed too since its checks began, sorted."""
    return sorted(set(changed) & set(moved))


def asks_the_tests(path: str) -> bool:
    """Whether ``path`` counts only when a test names it: Markdown, but the roadmap's index (which never counts), an
    item's records and a skill (which always do)."""
    name: str = path.rsplit("/", 1)[-1]
    return (
        path.endswith(".md")
        and path != "roadmap/INDEX.md"
        and not path.startswith(("roadmap/", "changes/"))
        and name != "SKILL.md"
    )


NEVER_SHARED: frozenset[str] = frozenset(
    {"roadmap/INDEX.md", "scripts/complexity_baseline.tsv", "scripts/function_size_baseline.json"}
)
"""Files that never send a pull request back to main (items 1863 and 3254): the roadmap's index and the two ratchets'
baselines, which most pull requests edit at their own lines."""


def counts(path: str, named_by_a_test: bool) -> bool:
    """Whether ``main`` changing ``path`` under the pull request sends it back to run its checks on main: every file
    but :data:`NEVER_SHARED` and Markdown no test names (``named_by_a_test``, read only for :func:`asks_the_tests`)."""
    if path in NEVER_SHARED:
        return False
    return named_by_a_test if asks_the_tests(path) else True


_HUNK: re.Pattern[str] = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def changed_spans(diff: str) -> list[tuple[int, int]]:
    """The first and last line of each change on the new side of a ``git diff -U0`` of one file; a deletion is the line
    it stood after."""
    return [(int(hunk[1]), int(hunk[1]) + max(int(hunk[2] or "1") - 1, 0)) for hunk in _HUNK.finditer(diff)]


def edits_are_near(ours: list[tuple[int, int]], theirs: list[tuple[int, int]], lines: int) -> bool:
    """Whether an edit of ``ours`` stands within ``lines`` lines of one of ``theirs``. A side with no span is a change
    Git shows no lines of (a binary file, a mode): nothing says it is far, so it is near."""
    if not ours or not theirs:
        return True
    return any(
        start - lines <= other_end and other_start <= end + lines
        for start, end in ours
        for other_start, other_end in theirs
    )


def counted_since(created_at: str, margin: timedelta) -> str:
    """The moment from which `main`'s commits count as unchecked: ``margin`` before the run was made (ISO 8601)."""
    made: datetime = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    return (made - margin).isoformat()


def latest_gate_run(runs: list[GateRun], head: str) -> GateRun:
    """The newest of ``runs`` (newest first, as `gh run list` gives them); raises when there is none for ``head``."""
    if not runs:
        raise MergeRefused(f"no run of the gate for the head {head}: push it, or wait for its run to start")
    return runs[0]


def declared_fixes(body: str) -> frozenset[int]:
    """The runs a pull request's ``body`` says it fixes: each ``Fixes-main-red:`` line's run ids or run links."""
    return fast_lane.declared_fixes(body)


TWIN_SECONDS: float = 2.0
"""How close two runs of one head must start to be twins of one pull request event (item 3083)."""


def deciding_ui_run(runs: list[UiRun]) -> UiRun:
    """The run of ``runs`` (one head's, newest first, never empty) that decides the merge: the newest, unless it was
    cancelled and a run of the same head that was not started within :data:`TWIN_SECONDS` of it. Marking a pull
    request ready can start two runs of a workflow for one head in the same second; the workflow's concurrency group
    cancels one, and `gh run list` may list the cancelled one first (item 3083). Any other cancelled newest run still
    decides: an older run of the head, such as a draft's that skipped its tests, proves nothing in its place."""
    newest: UiRun = runs[0]
    if newest.conclusion != "cancelled":
        return newest
    started: datetime = datetime.fromisoformat(newest.created_at.replace("Z", "+00:00"))
    for run in runs[1:]:
        other: datetime = datetime.fromisoformat(run.created_at.replace("Z", "+00:00"))
        if run.conclusion != "cancelled" and abs((other - started).total_seconds()) <= TWIN_SECONDS:
            return run
    return newest


def ui_refusal(workflow: str, runs: list[UiRun], head: str, reachable: bool, failed: str) -> str | None:
    """Why a pull request may not be merged for the UI workflow ``workflow``, given its ``runs`` for ``head`` (newest
    first, as `gh run list` gives them): its deciding run (:func:`deciding_ui_run`) is going, red or cancelled; or it
    has none and the change can
    reach the workflow (``reachable``, :func:`ui_ci.touches`). ``failed`` names the jobs that failed (empty when
    the run is not red).
    ``None`` when the deciding run succeeded, or there is none and the change reaches nothing there."""
    if not runs:
        if not reachable:
            return None
        return (
            f"{workflow} has no run for {head} and the change can reach it: wait for its run to start (a pull request "
            "starts it), or push the branch again"
        )
    run: UiRun = deciding_ui_run(runs)
    if run.status != "completed":
        return f"{workflow}'s run {run.run_id} for {head} is {run.status}: merge once it passed ({run.url})"
    if run.conclusion == "success":
        return None
    named: str = f" ({failed})" if failed else ""
    return (
        f"{workflow}'s run {run.run_id} for {head} ended {run.conclusion or 'without a conclusion'}{named}: fix it, or "
        f"quarantine a flaky test (scripts/quarantine.py), and merge again once it passed ({run.url})"
    )


# Matched against the changed paths by the gate's `changes` job. A unit test holds these to the workflow.
# The Mac window's packages, ios/DotEngine and ios/DotLook, are not among the desktop job's (item 3812): the engine job
# compiles and tests both for the Mac on the same pull request, and main's push runs desktop.yml for them.
GATE_DESKTOP_PATHS: str = r"^(desktop/|\.github/workflows/(desktop|gate)\.yml$)"
GATE_ENGINE_PATHS: str = (
    r"^(ios/DotEngine/|ios/DotLook/|docs/schemas/thread-sync\.schema\.json$|"
    r"tests/fixtures/needs_owner\.json$|\.github/workflows/gate\.yml$)"
)


def _required_native_jobs(workflow: str, paths: list[str]) -> tuple[str, ...]:
    """The native jobs a pull request must run, not the jobs reserved for main or the nights."""
    if workflow == "gate.yml":
        return tuple(
            name
            for name, pattern in (("desktop / desktop", GATE_DESKTOP_PATHS), ("engine", GATE_ENGINE_PATHS))
            if any(re.match(pattern, path) for path in paths)
        )
    if workflow == "ios.yml":
        # Item 3485: pull requests are compile-only on ios.yml (UI parts run at night and on demand).
        return ("build",) if ui_ci.ios_build(paths) else ()
    if workflow == "smoke-macos.yml":
        return ("smoke",) if ui_ci.smoke_affected(paths) else ()
    raise ValueError(f"unknown native workflow: {workflow}")


def _job_result(jobs: list[NativeJob], name: str) -> str:
    matched: list[NativeJob] = [job for job in jobs if job.name == name]
    if not matched:
        return "missing"
    if len(matched) != 1:
        return "ambiguous"
    job: NativeJob = matched[0]
    return (job.conclusion or "no conclusion") if job.status == "completed" else f"{job.status} status"


def _zero_smoke_selection(log: str) -> bool:
    # The selector reads the hosted impact map, which may pick unit tests only.
    # A selector-only draft does not print this decision. Since item 3199 a pull request's selector counts only the
    # files with a macOS-only test, and says so after the count.
    decision: re.Pattern[str] = re.compile(
        r"(?:\d{4}-\d{2}-\d{2}T[\d:.]+Z +)?smoke on macOS: (0 files|[1-9]\d* files|every file)"
        r"(?: with a macOS-only test)?"
    )
    decisions: list[str] = [match[1] for line in log.splitlines() if (match := decision.fullmatch(line.strip()))]
    return decisions == ["0 files"]


_IOS_SELECTION_LINE: re.Pattern[str] = re.compile(
    r"(?:\d{4}-\d{2}-\d{2}T[\d:.]+Z +)?\d+ files change; compile (True|False), parts (\[[^\]]*\])"
)


def _ios_delta_jobs(log: str) -> tuple[str, ...] | None:
    """Required jobs printed by main's ``ui_ci.py ios`` in the ``select`` log (item 3456), or ``None`` if absent or
    invalid (fail closed to the whole diff)."""
    matches: list[re.Match[str]] = [
        match for line in log.splitlines() if (match := _IOS_SELECTION_LINE.fullmatch(line.strip()))
    ]
    if len(matches) != 1:
        return None
    compile_flag, raw_parts = matches[0].groups()
    try:
        parsed: object = json.loads(raw_parts.replace("'", '"'))
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, list) or not all(isinstance(part, str) and part in ui_ci.IOS_PARTS for part in parsed):
        return None
    # Item 3485: pull requests run `build` only (UI test parts moved to night and manual runs).
    return ("build",) if compile_flag == "True" else ()


def missing_native_jobs(
    workflow: str, paths: list[str], jobs: list[NativeJob], smoke_selection_log: str
) -> tuple[str, ...]:
    """Required jobs that lack a unique completed success, with their actual result (or absence). Pure."""
    required: tuple[str, ...] = _required_native_jobs(workflow, paths)
    if workflow == "ios.yml" and _job_result(jobs, "select") == "success":
        narrowed: tuple[str, ...] | None = _ios_delta_jobs(smoke_selection_log)
        if narrowed is not None:
            required = narrowed
    missing: list[str] = []
    for name in required:
        result: str = _job_result(jobs, name)
        if result == "success":
            continue
        if (
            workflow == "smoke-macos.yml"
            and result in {"missing", "skipped"}
            and _job_result(jobs, "select") == "success"
            and _zero_smoke_selection(smoke_selection_log)
        ):
            continue
        missing.append(f"{name} ({result})")
    return tuple(missing)


def _native_refusal(workflow: str, run_id: int, missing: tuple[str, ...]) -> str:
    return (
        f"{workflow}'s run {run_id} did not pass required native jobs: {', '.join(missing)}; "
        "run the required jobs for this pull request and merge again once they passed"
    )


def red_main_refusal(red: frozenset[int], declared: frozenset[int]) -> str | None:
    """Why a pull request may not be merged over main's ``red`` runs, given the runs it ``declared`` it fixes; ``None``
    when main is not red or the pull request names one of the runs that make it red."""
    if not red or red & declared:
        return None
    runs: str = ", ".join(str(run) for run in sorted(red))
    named: str = (
        f" Its Fixes-main-red line names {', '.join(str(run) for run in sorted(declared))}, which is no red run now."
        if declared
        else ""
    )
    return (
        f"main's gate is red (runs {runs}): fix main first, and merge again once it is green.{named} A pull request "
        "that fixes it says so with a line `Fixes-main-red: <run id>` in its body, naming one of those runs"
    )


def skipped_checks_refusal(lane_refusal: str) -> str:
    """Why a pull request whose gate run skipped its `checks` job, and which is not prose alone, may not merge: it no
    longer takes the fast lane, ``lane_refusal`` saying why."""
    return (
        f"the gate's run skipped its `checks` job, and the pull request no longer takes the fast lane ({lane_refusal}) "
        "nor is it prose alone: push again without the `Local-checks:` line, or rerun the gate after the body changed, "
        "so that the full checks run"
    )


def _main_red() -> frozenset[int]:
    """The runs of the gate that make main red now (:func:`main_macos_green.red_now`); a state that cannot be read
    refuses the merge."""
    try:
        red: frozenset[int] = main_macos_green.red_now()
    except RuntimeError as unread:
        raise MergeRefused(f"whether main's gate is red cannot be read: {unread}") from unread
    return red


def _run_jobs(run_id: int) -> list[NativeJob]:
    """Read the selected run's job records, including skipped jobs, from GitHub."""
    raw: str = _run(["gh", "api", f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs?per_page=100"])
    try:
        listed: object = json.loads(raw)
    except json.JSONDecodeError as invalid:
        raise MergeRefused(f"the jobs of run {run_id} were not valid JSON: {invalid}") from invalid
    if not isinstance(listed, dict) or not isinstance(listed.get("jobs"), list):
        raise MergeRefused(f"the jobs of run {run_id} came back as {raw[:400]}")
    jobs: list[NativeJob] = []
    for row in listed["jobs"]:
        if not isinstance(row, dict):
            raise MergeRefused(f"run {run_id} returned a job record that was not an object")
        name, status, conclusion, job_id = (row.get(key) for key in ("name", "status", "conclusion", "id"))
        if (
            not isinstance(name, str)
            or not isinstance(status, str)
            or (conclusion is not None and not isinstance(conclusion, str))
            or type(job_id) is not int
        ):
            raise MergeRefused(f"run {run_id} returned an invalid job record for {name!r} (job {job_id!r})")
        jobs.append(NativeJob(name, status, conclusion, job_id))
    return jobs


def _checks_skipped(run_id: int, jobs: list[NativeJob]) -> bool:
    """Whether the gate skipped the job subject to the prose and fast-lane rules."""
    found: list[NativeJob] = [job for job in jobs if job.name == CHECKS_JOB]
    if not found:
        raise MergeRefused(f"the gate's run {run_id} has no `{CHECKS_JOB}` job")
    return found[0].conclusion == "skipped"


def _ui_runs(workflow: str, head: str) -> list[UiRun]:
    """The runs of ``workflow`` for the pull request's ``head``, newest first, read from GitHub."""
    raw: str = _run(
        [
            "gh", "run", "list", "--workflow", workflow, "--commit", head, "--event", "pull_request",
            "--json", "databaseId,createdAt,status,conclusion,url", "--limit", "5",
        ]
    )  # fmt: skip
    loaded: object = json.loads(raw)
    if not isinstance(loaded, list):
        raise MergeRefused(f"gh run list for {workflow} gave no list: {raw[:400]}")
    runs: list[UiRun] = []
    for item in loaded:
        if not isinstance(item, dict) or not isinstance(item.get("databaseId"), int):
            raise MergeRefused(f"gh run list for {workflow} gave a run with no id: {raw[:400]}")
        created: object = item.get("createdAt")
        if not isinstance(created, str) or not created:
            raise MergeRefused(f"gh run list for {workflow} gave a run with no time it was made: {raw[:400]}")
        runs.append(
            UiRun(
                workflow=workflow,
                run_id=item["databaseId"],
                status=str(item.get("status", "")),
                conclusion=str(item.get("conclusion", "")),
                url=str(item.get("url", "")),
                created_at=created,
            )
        )
    return runs


def _failed_jobs(run_id: int) -> str:
    """The names of the jobs of the run ``run_id`` that did not pass, for a refusal, read from GitHub."""
    raw: str = _run(
        [
            "gh", "api", f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs?per_page=100",
            "--jq", '[.jobs[] | select(.conclusion | IN("failure", "cancelled")) | .name] | join(", ")',
        ]
    )  # fmt: skip
    return raw.strip()


def _selection_log(workflow: str, jobs: list[NativeJob], required: tuple[str, ...]) -> str:
    """Fetch only the successful selector's log, and only when a required native job did not run."""
    if _job_result(jobs, "select") != "success":
        return ""
    if workflow == "smoke-macos.yml":
        needed: bool = _job_result(jobs, "smoke") in {"missing", "skipped"}
    elif workflow == "ios.yml":
        needed = any(_job_result(jobs, name) in {"missing", "skipped"} for name in required)
    else:
        return ""
    if not needed:
        return ""
    job_id: int = next(job.job_id for job in jobs if job.name == "select")
    # A job's log carries the colours of its echoed script lines, which gh refuses to print without this flag.
    return _run(["gh", "api", "--allow-escape-sequences", f"repos/{{owner}}/{{repo}}/actions/jobs/{job_id}/logs"])


def _smoke_selection_log(jobs: list[NativeJob]) -> str:
    return _selection_log("smoke-macos.yml", jobs, ("smoke",))


def _ui_refusals(head: str, changed: list[str]) -> list[str]:
    """Why each UI workflow holds the merge of the pull request whose head is ``head`` and which changes ``changed``;
    empty when none does."""
    refusals: list[str] = []
    for workflow in ui_ci.UI_WORKFLOWS:
        runs: list[UiRun] = _ui_runs(workflow, head)
        deciding: UiRun | None = deciding_ui_run(runs) if runs else None
        red: bool = deciding is not None and deciding.status == "completed" and deciding.conclusion != "success"
        refusal: str | None = ui_refusal(
            workflow,
            runs,
            head,
            ui_ci.touches(workflow, changed),
            _failed_jobs(deciding.run_id) if red and deciding is not None else "",
        )
        if refusal is not None:
            refusals.append(refusal)
            continue
        required: tuple[str, ...] = _required_native_jobs(workflow, changed)
        if deciding is not None and required:
            jobs: list[NativeJob] = _run_jobs(deciding.run_id)
            log: str = _selection_log(workflow, jobs, required)
            missing: tuple[str, ...] = missing_native_jobs(workflow, changed, jobs, log)
            if missing:
                refusals.append(f"{_native_refusal(workflow, deciding.run_id, missing)} ({deciding.url})")
    return refusals


def _lane_refusal(number: int) -> str | None:
    """Why the pull request ``number`` does not take the fast lane now (scripts/fast_lane.py), REVIEW.md read as main
    holds it; GitHub's answer that cannot be read refuses the merge."""
    try:
        return fast_lane.decide(number, _run(["git", "show", "origin/main:REVIEW.md"]))
    except RuntimeError as unread:
        raise MergeRefused(f"whether pull request {number} takes the fast lane cannot be read: {unread}") from unread


def _run(argv: list[str]) -> str:
    done: subprocess.CompletedProcess[str] = subprocess.run(argv, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise MergeRefused(f"{' '.join(argv)} failed ({done.returncode}): {done.stderr.strip()[:600]}")
    return done.stdout


def _holds(head: str, commit: str) -> bool:
    """Whether ``commit`` is ``head`` or one of its ancestors."""
    argv: list[str] = ["git", "merge-base", "--is-ancestor", commit, head]
    done: subprocess.CompletedProcess[str] = subprocess.run(argv, capture_output=True, text=True, check=False)
    if done.returncode not in (0, 1):
        raise MergeRefused(f"{' '.join(argv)} failed ({done.returncode}): {done.stderr.strip()[:600]}")
    return done.returncode == 0


def _moved_since(run: GateRun, head: str) -> list[str]:
    """The files `main`'s commits changed from :data:`MARGIN` before ``run`` was made, but for the commits ``head``
    holds: its checks ran on those (item 3821)."""
    argv: list[str] = [
        "git", "log", "--first-parent", f"--since={counted_since(run.created_at, MARGIN)}", "--name-only",
        "--no-renames", "--format=", "origin/main", f"^{head}",
    ]  # fmt: skip
    return [line for line in _run(argv).splitlines() if line]


def _merged_tree(head: str) -> str | None:
    """The tree the merge of ``head`` into `main` makes; ``None`` when Git finds a conflict."""
    argv: list[str] = ["git", "merge-tree", "--write-tree", "--no-messages", "origin/main", head]
    done: subprocess.CompletedProcess[str] = subprocess.run(argv, capture_output=True, text=True, check=False)
    if done.returncode not in (0, 1):
        raise MergeRefused(f"{' '.join(argv)} failed ({done.returncode}): {done.stderr.strip()[:600]}")
    return done.stdout.strip() if done.returncode == 0 else None


def _edited_together(path: str, head: str, merged: str | None) -> bool:
    """Whether the pull request and `main` changed ``path`` near each other, both read in the merge's own lines: what
    differs from ``head`` there is `main`'s, what differs from `main` is the pull request's."""
    if merged is None or path.startswith(WHOLE_FILE):
        return True
    main_side, pr_side = (
        changed_spans(
            _run(["git", "diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", side, merged, "--", path])
        )
        for side in (head, "origin/main")
    )
    return edits_are_near(pr_side, main_side, NEAR)


def _named_by_a_test(path: str, head: str) -> bool:
    """Whether a file under `tests/` of `main` or of ``head`` names ``path``'s file name in quotes."""
    name: str = path.rsplit("/", 1)[-1]
    argv: list[str] = [
        "git", "grep", "-q", "-F", "-e", f'"{name}"', "-e", f"'{name}'", "origin/main", head, "--", "tests",
    ]  # fmt: skip
    done: subprocess.CompletedProcess[str] = subprocess.run(argv, capture_output=True, text=True, check=False)
    if done.returncode not in (0, 1):
        raise MergeRefused(f"{' '.join(argv)} failed ({done.returncode}): {done.stderr.strip()[:600]}")
    return done.returncode == 0


def _gate_runs(head: str) -> list[GateRun]:
    raw: str = _run(
        [
            "gh", "run", "list", "--workflow", "gate.yml", "--commit", head, "--event", "pull_request",
            "--json", "databaseId,createdAt,status,conclusion", "--limit", "5",
        ]
    )  # fmt: skip
    loaded: object = json.loads(raw)
    if not isinstance(loaded, list):
        raise MergeRefused(f"gh run list gave no list: {raw[:400]}")
    runs: list[GateRun] = []
    for item in loaded:
        if not isinstance(item, dict) or not isinstance(item.get("databaseId"), int):
            raise MergeRefused(f"gh run list gave a run with no id: {raw[:400]}")
        created: object = item.get("createdAt")
        if not isinstance(created, str) or not created:
            raise MergeRefused(f"gh run list gave a run with no time it was made: {raw[:400]}")
        runs.append(
            GateRun(
                run_id=item["databaseId"],
                created_at=created,
                status=str(item.get("status", "")),
                conclusion=str(item.get("conclusion", "")),
            )
        )
    return runs


def opened_by_us(login: str, expected: str) -> bool:
    """Whether ``login`` is the account this automation acts as (``expected``, whoever `gh` is signed in as).

    An empty login, an empty account, or any other login is not. A pull request that only looks like docs is judged
    the same way: the opener is what matters."""
    return bool(expected) and login.casefold() == expected.casefold()


def _body(raw: str) -> str:
    """The body of a pull request, as `gh pr view --json body` says it; empty when it has none."""
    view: object = json.loads(raw)
    body: object = view.get("body") if isinstance(view, dict) else None
    return body if isinstance(body, str) else ""


def _state_head_author(raw: str) -> tuple[str, str, str, str]:
    """The state, the head, the head branch and the opener's login of a pull request, as `gh pr view --json
    headRefOid,headRefName,state,author` says them. A missing opener is an empty login, which
    :func:`opened_by_us` refuses; a missing head branch is empty, which refuses the merge itself, as the pull
    requests stacked on it cannot be found."""
    view: object = json.loads(raw)
    if not isinstance(view, dict):
        raise MergeRefused(f"gh pr view gave no object: {raw[:400]}")
    state: object = view.get("state")
    head: object = view.get("headRefOid")
    if not isinstance(state, str) or not isinstance(head, str) or not head:
        raise MergeRefused(f"gh pr view gave no state or head: {raw[:400]}")
    branch: object = view.get("headRefName")
    author: object = view.get("author")
    login: object = author.get("login") if isinstance(author, dict) else ""
    return state, head, branch if isinstance(branch, str) else "", login if isinstance(login, str) else ""


def stacked_numbers(raw: str) -> list[int]:
    """The numbers of the open pull requests `gh pr list --json number` gave, in number order, each once."""
    listed: object = json.loads(raw)
    if not isinstance(listed, list):
        raise MergeRefused(f"gh pr list gave no list: {raw[:400]}")
    numbers: set[int] = set()
    for item in listed:
        number: object = item.get("number") if isinstance(item, dict) else None
        if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
            raise MergeRefused(f"gh pr list gave a pull request with no number: {raw[:400]}")
        numbers.add(number)
    return sorted(numbers)


def retarget_commands(numbers: list[int]) -> list[list[str]]:
    """The commands that move each stacked pull request in ``numbers`` to `main`, in the order given."""
    return [["gh", "pr", "edit", str(number), "--base", "main"] for number in numbers]


def _move_stacked_to_main(number: int, branch: str) -> None:
    """Move every open pull request based on ``branch`` to `main`, before merging ``number`` deletes the branch
    and closes them (item 3274). One that cannot be moved refuses the merge, naming it."""
    if not branch:
        raise MergeRefused(
            f"pull request {number} gave no head branch, so the pull requests stacked on it cannot be moved to "
            "main before it is deleted: not merged"
        )
    try:
        listed: str = _run(["gh", "pr", "list", "--base", branch, "--state", "open", "--json", "number"])
        numbers: list[int] = stacked_numbers(listed)
    except MergeRefused as unread:
        raise MergeRefused(
            f"the open pull requests based on {branch} could not be read, so pull request {number} is not "
            f"merged: {unread}"
        ) from unread
    for stacked, command in zip(numbers, retarget_commands(numbers), strict=True):
        try:
            _run(command)
        except MergeRefused as refused:
            raise MergeRefused(
                f"stacked pull request {stacked} could not be moved to main, so pull request {number} is not "
                f"merged: {refused}"
            ) from refused
        print(f"moved stacked pull request {stacked} from {branch} to main")


def _actor() -> str:
    """The login `gh` is signed in as. Empty when it names none, which refuses every pull request."""
    return _run(["gh", "api", "user", "--jq", ".login"]).strip()


def _changed_files(number: int) -> list[str]:
    """Every file the pull request ``number`` changes, read page by page from GitHub's REST API (`gh pr view` gives
    100 at most), including both paths of a rename like the workflows' `git diff --no-renames`."""
    return [
        line
        for line in _run(
            [
                "gh",
                "api",
                "--paginate",
                f"repos/{{owner}}/{{repo}}/pulls/{number}/files",
                "--jq",
                ".[] | .filename, (.previous_filename // empty)",
            ]
        ).splitlines()
        if line
    ]


def merge(number: int, method: str) -> int:
    """Merge the pull request ``number`` by ``method``, or bring it up to main; the script's exit code.

    A pull request opened by anyone but the account this automation acts as is left alone: no update of its branch
    and no merge."""
    view: str = _run(["gh", "pr", "view", str(number), "--json", "headRefOid,headRefName,state,author,body"])
    state, head, branch, login = _state_head_author(view)
    expected: str = _actor()
    if not opened_by_us(login, expected):
        who: str = login or "an unknown actor"
        account: str = f" ({expected})" if expected else ""
        raise MergeRefused(
            f"pull request {number} was opened by {who}, not by the account this automation acts as{account}: "
            "left alone"
        )
    changed: list[str] = _changed_files(number)
    if state != "OPEN":
        raise MergeRefused(f"pull request {number} is {state}, not open")
    if not changed:
        raise MergeRefused(f"pull request {number} changes no file")
    red: frozenset[int] = _main_red()
    refusal: str | None = red_main_refusal(red, declared_fixes(_body(view)))
    if refusal is not None:
        raise MergeRefused(refusal)
    if red:
        print(f"main's gate is red (runs {', '.join(str(run) for run in sorted(red))}); pull request {number} says "
              "it fixes it")  # fmt: skip
    run: GateRun = latest_gate_run(_gate_runs(head), head)
    if run.status != "completed" or run.conclusion != "success":
        raise MergeRefused(
            f"the gate's run {run.run_id} for {head} is {run.status}/{run.conclusion or 'none'}: merge once it passed"
        )
    gate_jobs: list[NativeJob] = _run_jobs(run.run_id)
    missing: tuple[str, ...] = missing_native_jobs("gate.yml", changed, gate_jobs, "")
    if missing:
        raise MergeRefused(_native_refusal("gate.yml", run.run_id, missing))
    held: list[str] = _ui_refusals(head, changed)
    if held:
        raise MergeRefused("; ".join(held))
    _run(["git", "fetch", "--quiet", "origin", "main", head])
    # Prose alone, or a fast-lane fix of a red main, skips the gate's `checks`: either must still hold.
    if _checks_skipped(run.run_id, gate_jobs) and not prose_ci.prose_only(changed):
        lane: str | None = _lane_refusal(number)
        if lane is not None:
            raise MergeRefused(skipped_checks_refusal(lane))
    # A head brought up to main since (item 1078): its checks ran on main as it is, every file of it.
    moved: list[str] = [] if _holds(head, "origin/main") else _moved_since(run, head)
    shared: list[str] = [
        path
        for path in shared_files(changed, moved)
        if counts(path, asks_the_tests(path) and _named_by_a_test(path, head))
    ]
    if shared:
        merged: str | None = _merged_tree(head)
        shared = [path for path in shared if _edited_together(path, head, merged)]
    if shared:
        _run(["gh", "pr", "update-branch", str(number)])
        print(f"main changed {', '.join(shared)} since the checks of {head} began: brought up to main; merge again "
              "once its checks pass")  # fmt: skip
        return 2
    _move_stacked_to_main(number, branch)
    _run(["gh", "pr", "merge", str(number), f"--{method}", "--delete-branch", "--match-head-commit", head])
    print(f"merged pull request {number} at {head} ({method})")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[0].isdigit() or argv[1] not in _METHODS:
        print(__doc__, file=sys.stderr)
        return 1
    try:
        return merge(int(argv[0]), argv[1])
    except MergeRefused as refused:
        print(f"not merged: {refused}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
