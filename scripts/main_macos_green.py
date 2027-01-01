"""Whether main's newest commit has passed its gate and the nights are green, and the issues that say when main is red
(item 1899).

Merges and the deploy are held by different things (the owner's decisions of 2026-12-06):

- Only the gate holds a merge. The gate's run of main (gate.yml's ``ci``: the Linux checks and the tests the push can
  reach, and every test on Linux at night) holds merges while it is red (:func:`red_now`, read by scripts/merge_pr.py)
  and keeps the issue "main is red on macOS". A red night of the browser's, the iPhone's and macOS's own suites
  (browser.yml, ios.yml, smoke-macos.yml) holds no merge; a pull request's own selected runs of ios.yml and
  smoke-macos.yml hold its merge (items 3039 and 3040), because over 2026-12-01..06 ios.yml passed 19 of 52 finished
  runs on main and browser.yml 8 of 36, nearly all reds flaky UI tests that held every merge for hours.
- The deploy needs the gate green and a green night (:func:`deploy_verdict`): the newest completed scheduled or manual
  run on main of each night workflow, the gate's own among them (:data:`NIGHT_WORKFLOWS`), must have passed
  (:func:`night_run`, :func:`night_problem`). A night before which nothing changed ran nothing and is green, as the
  green one it stands on was (.github/actions/moved, item 4489).
- A red run of ios.yml or browser.yml on main opens, or tells again, one fix item of its own, the issue "<workflow> is
  red on main" labelled :data:`SUITE_LABEL`, naming each failing test and the run, and closes it when a later run of
  that suite on main passes (:func:`_report_suite`); smoke-macos.yml keeps its own in its own `report` job. A flaky
  test is quarantined (scripts/quarantine.py), so it no longer turns its job red.

The commands:

- ``check``: what to read before updating the owner's Dot (docs/development.md). It prints the gate's run of the
  commit, then each night workflow's newest completed scheduled or manual run, naming the workflow and the run's page
  of each that is red or has no run yet, then the verdict ``main <sha> on macOS: green|red|pending`` and exits 0, 1 or
  2 by it: green only when the gate passed and every night's newest run passed. A night's run still going or cancelled
  is passed over, as is a push's or a pull request's; a night with no such run yet is not green.
- ``report``: the last job of the gate, ios.yml and browser.yml on main runs it (``--this-run``: its own run, not
  finished while it runs, is read from its other jobs). The gate's red opens the issue "main is red on macOS", or adds
  a comment to the open one, with the jobs that failed, and its green closes it; an iPhone or browser run keeps its
  own fix item.

The run ``check`` reads of the gate is its newest for the commit (the push's own or a run by hand's). A commit with no
gate run yet is pending. A gate's run of main goes to its end (item 4224), and a newer push takes the place of the one
that waits behind it, so the newest commit's run is the one that comes; a newer push cancels ios.yml's push run, still
going or waiting. A run so replaced says nothing of its commit (:func:`says_nothing`): it is passed over as if it had
not run, by ``check``, by ``report`` (its own run's report included, which then leaves the issue as it is) and by
:func:`red_now`. Replaced is a run cancelled before a job began, and one of ios.yml's push runs, each of its jobs that
did not pass cancelled (its summary job aside, :func:`only_cancelled`), with a newer push run on main made after it and
by the time its jobs were cancelled (:func:`replaced`). A gate's run cancelled once its jobs had begun timed out or was
stopped by hand, whatever push waits behind it, and is red.
So is a run of the gate, or a push's run of ios.yml, that GitHub had no machine for (:func:`no_machine`); nothing starts
such a run again by itself, so the gate's commit stays pending until the next push or a rerun, and the iPhone app's fix
item is left as it is.

Stdlib only, as the job that runs it installs nothing; GitHub is asked through ``gh``.
"""

import importlib.util
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Literal

ISSUE_TITLE: str = "main is red on macOS"
GATE: str = "gate.yml"
IOS: str = "ios.yml"
BROWSER: str = "browser.yml"
SMOKE_MACOS: str = "smoke-macos.yml"
# The workflows that run whole at night and when asked: the owner's deploy waits for all of them
# (:func:`night_problem`).
# The gate's runs every test on Linux then, where a push to main runs those it can reach.
NIGHT_WORKFLOWS: tuple[str, ...] = (GATE, BROWSER, IOS, SMOKE_MACOS)
# The events of a night's run: its schedule, and a run asked for by hand (``gh workflow run``).
NIGHT_EVENTS: frozenset[str] = frozenset({"schedule", "workflow_dispatch"})
# How many of a night workflow's newest completed runs of each event are read; cancelled ones are skipped among them.
NIGHT_RUNS_READ: int = 30
SUITE_LABEL: str = "flaky-or-red-suite"
SUITE_LABEL_SAYS: str = "A UI suite is red on main: fix or quarantine the test (scripts/quarantine.py)"
GREEN: frozenset[str] = frozenset({"success", "skipped"})
# The job of each workflow that runs ``report`` (gate.yml, ios.yml, browser.yml): its own run is read from its other
# jobs.
REPORT_JOB: str = "main-health"
# Who opens that job's issues and writes its comments: anybody else can do both on a public repository.
REPORTER: str = "github-actions"
_RUN_LINK: re.Pattern[str] = re.compile(r"/actions/runs/(\d+)")

Verdict = Literal["green", "red", "pending"]


def _sibling(name: str) -> ModuleType:
    """The script ``name`` beside this one, loaded by its path, as this one is run by its path and tests load it so."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    if spec is None or spec.loader is None:
        raise ImportError(f"scripts/{name}.py cannot be loaded")
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


quarantine: ModuleType = _sibling("quarantine")


@dataclass(frozen=True)
class Run:
    """The newest run of one workflow for the commit: its state, its page, and the jobs that failed in it."""

    workflow: str
    status: str
    conclusion: str
    url: str
    failed_jobs: tuple[str, ...]


def verdict(runs: list[Run]) -> Verdict:
    """Red when a finished run did not pass; pending while the gate has no run or one is not finished; else green."""
    if any(run.status == "completed" and run.conclusion not in GREEN for run in runs):
        return "red"
    if not any(run.workflow == GATE for run in runs) or any(run.status != "completed" for run in runs):
        return "pending"
    return "green"


def deploy_verdict(runs: list[Run], nights: list[str]) -> Verdict:
    """Whether the owner's Dot may be updated to the commit of ``runs``: the gate's verdict, and green only when no
    night is red or missing (``nights``: what :func:`night_problem` said of each)."""
    said: Verdict = verdict([run for run in runs if run.workflow == GATE])
    if said == "green" and nights:
        return "red"
    return said


def report_body(sha: str, runs: list[Run]) -> str:
    """The issue's words for a red commit: each run that failed and its failed jobs."""
    lines: list[str] = [f"main's commit {sha} failed the gate:", ""]
    for run in runs:
        if run.status == "completed" and run.conclusion not in GREEN:
            jobs: str = ", ".join(run.failed_jobs) or "no job named"
            lines.append(f"- {run.workflow}: {run.conclusion} ({jobs}) {run.url}")
    lines += [
        "",
        "Fix main before anything else is merged (only a pull request with a `Fixes-main-red:` line naming this run "
        "goes in); the owner's Dot is not updated until the gate is green.",
    ]
    return "\n".join(lines)


def run_ids(text: str) -> frozenset[int]:
    """The ids of the runs whose pages ``text`` links (``.../actions/runs/<id>``)."""
    return frozenset(int(found) for found in _RUN_LINK.findall(text))


def red_run_ids(runs: list[Run]) -> frozenset[int]:
    """The ids of the finished runs of ``runs`` that did not pass."""
    return frozenset(
        found for run in runs if run.status == "completed" and run.conclusion not in GREEN for found in run_ids(run.url)
    )


def failed_tests(log: str) -> frozenset[str]:
    """The tests a pytest log says failed or errored (its ``FAILED`` and ``ERROR tests/...`` lines), without colours."""
    return quarantine.pytest_failures(log)


def _gh(arguments: list[str]) -> str:
    """``gh`` with the arguments; its error, with what was asked, when it fails."""
    done: subprocess.CompletedProcess[str] = subprocess.run(
        ["gh", *arguments], check=False, capture_output=True, text=True
    )
    if done.returncode != 0:
        raise RuntimeError(f"gh {' '.join(arguments)} failed ({done.returncode}): {done.stderr.strip()}")
    return done.stdout


def _main_sha() -> str:
    return _gh(["api", "repos/{owner}/{repo}/commits/main", "--jq", ".sha"]).strip()


def _jobs(run_id: str) -> list[dict[str, object]]:
    listed: object = json.loads(_gh(["api", f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs?per_page=100"]))
    if not isinstance(listed, dict) or not isinstance(listed.get("jobs"), list):
        raise RuntimeError(f"the jobs of run {run_id} came back as {listed!r}")
    return [job for job in listed["jobs"] if isinstance(job, dict)]


def _failed(jobs: list[dict[str, object]]) -> tuple[str, ...]:
    return tuple(str(job.get("name")) for job in jobs if job.get("conclusion") not in (*GREEN, None))


# The job of each macOS workflow that only says whether its other jobs passed (gate.yml's `ci`, ios.yml's `ios`): it
# fails when one of them was cancelled, so its red beside cancelled jobs alone is no failure of its own.
SUMMARY_JOB: dict[str, str] = {GATE: "ci", IOS: "ios"}


def only_cancelled(workflow: str, jobs: list[dict[str, object]]) -> bool:
    """Whether a run of ``workflow`` with its ``jobs`` was cancelled and nothing in it failed: one of them, but the
    report's own, ended cancelled, and every other that did not pass did too, but the summary job
    (:data:`SUMMARY_JOB`), which fails for a cancelled one. A job that failed or has not ended keeps the run red,
    whatever cancelled the rest; a cancel no newer run made (a timeout, a stop) is told apart by :func:`replaced`.
    GitHub calls such a run ``cancelled`` or ``failure`` by how its summary job ended, so the jobs are read, not the
    run's conclusion."""
    judged: list[dict[str, object]] = [
        job for job in jobs if job.get("name") not in (REPORT_JOB, SUMMARY_JOB.get(workflow))
    ]
    return any(job.get("conclusion") == "cancelled" for job in judged) and all(
        job.get("conclusion") in (*GREEN, "cancelled") for job in judged
    )


def no_machine(workflow: str, run: dict[str, object], jobs: list[dict[str, object]]) -> bool:
    """Whether ``run`` of the gate, or a push's run of ios.yml, failed nothing in its ``jobs`` (:func:`only_cancelled`)
    and every job of it that was cancelled never had a machine (its ``runner_id`` is 0): GitHub cancels one it finds no
    runner for in a quarter of an hour (items 3866 and 3886). Such a job did no step, so it says nothing of the commit,
    as one still in the queue does, whoever ended its wait. Not for a night's run, ios.yml's whole one included: a night
    with no machine is still one that did not pass."""
    waited: list[dict[str, object]] = [
        job for job in jobs if job.get("name") != REPORT_JOB and job.get("conclusion") == "cancelled"
    ]
    read: bool = workflow == GATE or (workflow == IOS and run.get("event") == "push")
    return read and only_cancelled(workflow, jobs) and all(job.get("runner_id") == 0 for job in waited)


# The events of a run of main in the group a newer run cancels a going one in (ios.yml). The gate's runs of main go to
# their end (item 4224). A pull request's run is never one: a fork's pull request from a branch named main is listed
# under `branch=main` too, and any GitHub user can make one (dependabot-merge.yml filters it out for the same reason).
# ios.yml's whole runs (the night's, by hand) have a group of their own, never cancelled for a newer run.
GROUP_EVENTS: dict[str, frozenset[str]] = {IOS: frozenset({"push"})}


def cancelled_at(jobs: list[dict[str, object]]) -> str:
    """When a run's ``jobs`` were cancelled: the latest end of those, but the report's own, that ended cancelled; ""
    when none did."""
    return max(
        (
            str(job.get("completed_at") or "")
            for job in jobs
            if job.get("name") != REPORT_JOB and job.get("conclusion") == "cancelled"
        ),
        default="",
    )


def _made(run: dict[str, object]) -> tuple[str, int]:
    """When ``run`` was made, its id breaking a tie: two pushes in the same second make runs of the same time."""
    return str(run.get("created_at", "")), int(str(run.get("id") or 0))


def in_group(workflow: str, runs: list[dict[str, object]]) -> list[dict[str, object]]:
    """Those of ``runs`` (GitHub's runs of ``workflow`` listed under `branch=main`) in main's cancelling group
    (:data:`GROUP_EVENTS`)."""
    events: frozenset[str] = GROUP_EVENTS.get(workflow, frozenset())
    return [run for run in runs if run.get("event") in events]


def replaced(run: dict[str, object], when_cancelled: str, group: list[dict[str, object]]) -> bool:
    """Whether ``run`` of main, whose jobs were cancelled at ``when_cancelled``, was cancelled for a newer run of its
    group: one of ``group`` (:func:`in_group`) made after it and no later than the cancel. A newer run cancels the
    older at once, as it is made, so the run that came next is the one that did; the newest run of the group may have
    come long after, more pushes having followed, and says nothing of it. A job that timed out or a stop by hand, with
    no run of the group made by then, cancelled for no newer run, and that red stands (item 2500)."""
    if not when_cancelled:
        return False
    return any(_made(other) > _made(run) and str(other.get("created_at", "")) <= when_cancelled for other in group)


def _group_runs(workflow: str, made: str, when_cancelled: str) -> list[dict[str, object]]:
    """The runs of ``workflow``'s group on main made from ``made`` to ``when_cancelled`` (GitHub's `created` range
    counts both ends): the one that cancelled a run made at ``made`` is among them however many came later."""
    listed: object = json.loads(
        _gh(
            [
                "api",
                f"repos/{{owner}}/{{repo}}/actions/workflows/{workflow}/runs"
                f"?branch=main&created={made}..{when_cancelled}&per_page=100",
            ]
        )
    )
    if not isinstance(listed, dict) or not isinstance(listed.get("workflow_runs"), list):
        raise RuntimeError(
            f"the runs of {workflow} on main made from {made} to {when_cancelled} came back as {listed!r}"
        )
    return in_group(workflow, [r for r in listed["workflow_runs"] if isinstance(r, dict)])


def _replaced(workflow: str, run: dict[str, object], jobs: list[dict[str, object]]) -> bool:
    """Whether ``run`` of ``workflow`` on main, with its ``jobs``, was cancelled for a newer run of its group
    (:func:`replaced`). Only ios.yml's push runs cancel a going run of main for a newer one; a cancelled run of the
    gate, of the browser suite, or of ios.yml's whole runs, is a stop."""
    if run.get("event") not in GROUP_EVENTS.get(workflow, frozenset()):
        return False
    when_cancelled: str = cancelled_at(jobs)
    if not when_cancelled:
        return False
    return replaced(run, when_cancelled, _group_runs(workflow, str(run.get("created_at", "")), when_cancelled))


def says_nothing(workflow: str, run: dict[str, object], jobs: list[dict[str, object]]) -> bool:
    """Whether ``run`` of ``workflow`` on main, with its ``jobs``, says nothing of its commit: cancelled before any of
    its jobs began, as a newer waiting run replaces one (item 1011), or only cancelled (:func:`only_cancelled`, no job
    failed) for a newer run of its group (:func:`_replaced`), as a newer push to main cancels ios.yml's push run still
    going, or only cancelled for want of a machine (:func:`no_machine`). A run with a failed job, one cancelled with no
    newer run made (a job that timed out, a stop; item 2500), and a gate's run cancelled once it had begun, are red."""
    if run.get("conclusion") == "cancelled" and not any(job.get("started_at") for job in jobs):
        return True
    return no_machine(workflow, run, jobs) or (only_cancelled(workflow, jobs) and _replaced(workflow, run, jobs))


def this_run(workflow: str, url: str, jobs: list[dict[str, object]]) -> Run:
    """The run the report job is part of, from its other jobs: it is not finished while the report runs."""
    others: list[dict[str, object]] = [job for job in jobs if job.get("name") != REPORT_JOB]
    failed: tuple[str, ...] = _failed(others)
    finished: bool = all(job.get("status") == "completed" for job in others)
    ended: str = "cancelled" if only_cancelled(workflow, others) else "failure"
    return Run(
        workflow=workflow,
        status="completed" if finished or failed else "in_progress",
        conclusion=ended if failed else "success" if finished else "",
        url=url,
        failed_jobs=failed,
    )


def newest(runs: list[dict[str, object]]) -> dict[str, object] | None:
    """The newest of the gate's ``runs`` GitHub listed (``None`` when there is none)."""
    return max(runs, key=_made) if runs else None


def _listed_runs(workflow: str, query: str) -> list[dict[str, object]]:
    """The runs of ``workflow`` on main that GitHub lists for ``query`` (the rest of the URL's query string)."""
    listed: object = json.loads(
        _gh(["api", f"repos/{{owner}}/{{repo}}/actions/workflows/{workflow}/runs?branch=main&{query}"])
    )
    if not isinstance(listed, dict) or not isinstance(listed.get("workflow_runs"), list):
        raise RuntimeError(f"the runs of {workflow} ({query}) came back as {listed!r}")
    return [r for r in listed["workflow_runs"] if isinstance(r, dict)]


def night_run(runs: list[dict[str, object]]) -> dict[str, object] | None:
    """The run that speaks for a night workflow among ``runs`` (its runs on main): the newest completed one made by its
    schedule or by hand (:data:`NIGHT_EVENTS`) that was not cancelled; ``None`` when there is none. A run still going
    is not waited for, a cancelled one says nothing, a push's or a pull request's run is no night's."""
    spoken: list[dict[str, object]] = [
        run
        for run in runs
        if run.get("event") in NIGHT_EVENTS
        and run.get("status") == "completed"
        and run.get("conclusion") != "cancelled"
    ]
    return max(spoken, key=_made) if spoken else None


def night_problem(workflow: str, run: dict[str, object] | None) -> str:
    """Why the night ``workflow`` is not green, naming it and its run: ``run`` is :func:`night_run`'s answer. "" when
    the run passed: only ``success`` is green here, as a skipped or timed-out run proves nothing."""
    if run is None:
        return f"{workflow} has no completed scheduled or manual run on main yet: not green"
    if run.get("conclusion") == "success":
        return ""
    ended: object = run.get("conclusion")
    return f"{workflow} is red on main: its newest completed night run ended {ended}: {run.get('html_url')}"


def night_summary(workflow: str, run: dict[str, object] | None) -> str:
    """The line ``check`` prints for a night that is green: its workflow, how its newest run ended and its page."""
    if run is None:
        return f"{workflow}: no night run"
    return f"{workflow}: night run {run.get('conclusion')} {run.get('html_url')}"


def _night_runs(workflow: str) -> list[dict[str, object]]:
    """The newest completed runs on main of the night ``workflow`` that its schedule made, and those asked for by hand
    (:data:`NIGHT_EVENTS`; GitHub lists one event at a time)."""
    found: list[dict[str, object]] = []
    for event in sorted(NIGHT_EVENTS):
        found += _listed_runs(workflow, f"event={event}&status=completed&per_page={NIGHT_RUNS_READ}")
    return found


def _runs(sha: str) -> list[Run]:
    """The gate's run that speaks for main's commit ``sha`` (:func:`newest`): none when it says nothing of its commit
    (:func:`says_nothing`) or has not begun. A pull request's is none of main's: one from a fork's branch named main is
    listed here too, and anybody can open it."""
    listed: list[dict[str, object]] = _listed_runs(GATE, f"head_sha={sha}")
    chosen: dict[str, object] | None = newest([run for run in listed if run.get("event") != "pull_request"])
    if chosen is None:
        return []
    url: str = str(chosen.get("html_url", ""))
    status: str = str(chosen.get("status", ""))
    conclusion: str = str(chosen.get("conclusion") or "")
    jobs_done: list[dict[str, object]] = (
        _jobs(str(chosen["id"])) if status == "completed" and conclusion not in GREEN else []
    )
    if status == "completed" and conclusion not in GREEN and says_nothing(GATE, chosen, jobs_done):
        print(
            f"{GATE}: {url} was cancelled for a newer run of main or got no machine; it says nothing of {sha}",
            file=sys.stderr,
        )
        return []
    failed: tuple[str, ...] = _failed(jobs_done)
    return [Run(workflow=GATE, status=status, conclusion=conclusion, url=url, failed_jobs=failed)]


def _job_log(job_id: object) -> str:
    """The log of the job ``job_id``; "" when GitHub does not give it (gone, or a runner that left none), so the job
    is named in the report as one that failed with no test named."""
    try:
        return _gh(["api", "--allow-escape-sequences", f"repos/{{owner}}/{{repo}}/actions/jobs/{job_id}/logs"])
    except RuntimeError as error:
        print(f"the log of job {job_id} could not be read: {error}", file=sys.stderr)
        return ""


def suite_failures(workflow: str, log: str) -> frozenset[str]:
    """The tests a failed job's ``log`` of the UI suite ``workflow`` names: pytest's for the browser suite, the XCTests
    whose last try failed for the iPhone app (scripts/quarantine.py reads both)."""
    return quarantine.xctest_failures(log) if workflow == IOS else quarantine.pytest_failures(log)


def suite_issue_title(workflow: str) -> str:
    """The title of the one fix item a UI suite's red on main keeps open (:func:`_report_suite`)."""
    return f"{workflow} is red on main"


def suite_body(run: Run, sha: str, tests: dict[str, frozenset[str]], quarantined: frozenset[str]) -> str:
    """The fix item's words for a red run of a UI suite: its run, each failed job and the tests it names (``tests``,
    by job; one marked when it is already ``quarantined``, its job red for another test), and what to do."""
    lines: list[str] = [f"{run.workflow} failed on main at {sha}: {run.url}", ""]
    for job in run.failed_jobs:
        named: frozenset[str] = tests.get(job, frozenset())
        if not named:
            lines.append(f"- {job}: failed, no test named (it broke before or around its tests; read its log)")
            continue
        for test in sorted(named):
            lines.append(f"- {job}: `{test}`{' (quarantined)' if test in quarantined else ''}")
    lines += [
        "",
        f"Only the gate blocks merges (the owner's decision of 2026-12-06): a red {run.workflow} on main holds no "
        "merge, and this item is how it is seen; the owner's deploy waits for the night's runs to pass "
        "(`scripts/main_macos_green.py check`). Put it at the top of the TODO: fix the test "
        "at its root, or, when it failed and then passed on a rerun of the same commit, quarantine it with "
        "`scripts/quarantine.py add` (tests/quarantine.toml says the rules). It closes when a later run of "
        f"{run.workflow} on main passes.",
    ]
    return "\n".join(lines)


def _open_issue(title: str) -> int | None:
    """The oldest open issue of the workflows' own with exactly this title."""
    # Asked for by its author too, as GitHub answers with so many at most, and strangers' could fill them.
    asked: str = f'in:title "{title}" author:app/{REPORTER}'
    listed: object = json.loads(
        _gh(["issue", "list", "--state", "open", "--search", asked, "--json", "number,title,author"])
    )
    if not isinstance(listed, list):
        raise RuntimeError(f"the open issues came back as {listed!r}")
    numbers: list[int] = [
        int(issue["number"])
        for issue in listed
        if isinstance(issue, dict)
        and issue.get("title") == title
        and (issue.get("author") or {}).get("login") == f"app/{REPORTER}"
    ]
    return min(numbers) if numbers else None


def _report(sha: str, said: Verdict, runs: list[Run]) -> None:
    """The issue "main is red on macOS" for the gate's verdict ``said`` on ``sha``: opened, or told again, when red;
    closed when green; left while pending."""
    issue: int | None = _open_issue(ISSUE_TITLE)
    if said == "red":
        body: str = report_body(sha, runs)
        if issue is None:
            _gh(["issue", "create", "--title", ISSUE_TITLE, "--body", body])
        else:
            _gh(["issue", "comment", str(issue), "--body", body])
    elif said == "green" and issue is not None:
        _gh(["issue", "close", str(issue), "--comment", f"main's commit {sha} passed the gate."])


def _report_suite(sha: str, run: Run, jobs: list[dict[str, object]], partial: bool) -> None:
    """The fix item of a UI suite's ``run`` on main (labelled :data:`SUITE_LABEL`): opened, or told again, when it
    failed, naming each failed job's tests from its log; closed when it passed, but not by a ``partial`` run (an iPhone
    push's short set, which does not rerun what a night's whole run found red); left while it is not finished."""
    title: str = suite_issue_title(run.workflow)
    issue: int | None = _open_issue(title)
    if run.status != "completed":
        return
    if run.conclusion in GREEN:
        if issue is not None and not partial:
            _gh(["issue", "close", str(issue), "--comment", f"{run.workflow} passed on main at {sha}: {run.url}"])
        return
    tests: dict[str, frozenset[str]] = {
        str(job.get("name")): suite_failures(run.workflow, _job_log(job.get("id")))
        for job in jobs
        if job.get("conclusion") == "failure" and str(job.get("name")) in run.failed_jobs
    }
    listed: frozenset[str] = frozenset(entry.id for entry in quarantine.load(quarantine.LIST.read_text()))
    body: str = suite_body(run, sha, tests, listed)
    if issue is None:
        _gh(["label", "create", SUITE_LABEL, "--force", "--color", "d93f0b", "--description", SUITE_LABEL_SAYS])
        _gh(["issue", "create", "--title", title, "--label", SUITE_LABEL, "--body", body])
    else:
        _gh(["issue", "comment", str(issue), "--body", body])


def _latest_report(number: int) -> str:
    """The issue ``number``'s latest red report: the newest comment of the workflow's own, or its body when it has none
    (each red verdict after the first is a comment, :func:`_report`)."""
    view: object = json.loads(_gh(["issue", "view", str(number), "--json", "body,comments"]))
    if not isinstance(view, dict):
        raise RuntimeError(f"the issue {number} came back as {view!r}")
    comments: object = view.get("comments")
    said: list[str] = (
        [
            str(comment.get("body") or "")
            for comment in comments
            if isinstance(comment, dict) and (comment.get("author") or {}).get("login") == REPORTER
        ]
        if isinstance(comments, list)
        else []
    )
    return said[-1] if said else str(view.get("body") or "")


def _cancelled(run_id: int) -> bool:
    """Whether the run ``run_id``, linked by the issue's report, holds no merge: it is no run of the gate (a report
    from before only the gate blocked links the UI suites' runs too), or it says nothing of its commit
    (:func:`says_nothing`)."""
    run: object = json.loads(_gh(["api", f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}"]))
    if not isinstance(run, dict):
        raise RuntimeError(f"the run {run_id} came back as {run!r}")
    workflow: str = str(run.get("path", "")).rsplit("/", 1)[-1]
    return workflow != GATE or says_nothing(workflow, run, _jobs(str(run_id)))


def _gate_red(sha: str, runs: list[Run]) -> frozenset[int]:
    """The gate's runs that make main red now, given main's newest commit ``sha`` and its ``runs``: its finished red
    run; none once it passed; and while it is still to come, those the open issue's latest report links (but a run
    that holds no merge, :func:`_cancelled`). An open issue whose latest report links no run cannot be told, and
    raises."""
    gate: list[Run] = [run for run in runs if run.workflow == GATE]
    said: Verdict = verdict(gate)
    if said == "red":
        return red_run_ids(gate)
    if said == "green":
        return frozenset()
    issue: int | None = _open_issue(ISSUE_TITLE)
    if issue is None:
        return frozenset()
    report: str = _latest_report(issue)
    linked: frozenset[int] = run_ids(report)
    if not linked:
        raise RuntimeError(
            f"the issue {issue} ({ISSUE_TITLE}) is open and its latest report links no run: read it, and close it or "
            "fix main"
        )
    return frozenset(found for found in linked if not _cancelled(found))


def red_now() -> frozenset[int]:
    """The runs of the gate that make main red now, empty while it is not: what holds merges (scripts/merge_pr.py,
    item 2100). Only the gate blocks (the owner's decision of 2026-12-06): a red iPhone or browser run opens its own
    fix item instead (:func:`_report_suite`)."""
    sha: str = _main_sha()
    return _gate_red(sha, _runs(sha))


def _this_run(current: str) -> tuple[str, Run, list[dict[str, object]], bool] | None:
    """The workflow, the run, its jobs and whether it is partial (an iPhone push's short set: ios.yml's whole runs are
    the night's and by hand) of the run ``current`` whose report job asks; ``None`` when it was cancelled for a newer
    run of main, or for want of a machine, and says nothing of its commit."""
    listed: object = json.loads(_gh(["api", f"repos/{{owner}}/{{repo}}/actions/runs/{current}"]))
    if not isinstance(listed, dict):
        raise RuntimeError(f"the run {current} came back as {listed!r}")
    workflow: str = str(listed.get("path", "")).rsplit("/", 1)[-1]
    jobs: list[dict[str, object]] = _jobs(current)
    if no_machine(workflow, listed, jobs) or (only_cancelled(workflow, jobs) and _replaced(workflow, listed, jobs)):
        print(
            f"{workflow}: this run was cancelled for a newer run of main or got no machine; it says nothing",
            file=sys.stderr,
        )
        return None
    partial: bool = workflow == IOS and listed.get("event") == "push"
    return workflow, this_run(workflow, str(listed.get("html_url", "")), jobs), jobs, partial


def report(sha: str, current: str) -> None:
    """The report job of the run ``current`` at ``sha``: the gate's keeps the issue "main is red on macOS", which holds
    merges; the iPhone app's and the browser suite's each keep their own fix item, which holds nothing."""
    found: tuple[str, Run, list[dict[str, object]], bool] | None = _this_run(current)
    if found is None:
        return
    workflow, run, jobs, partial = found
    print(f"{workflow}: {run.status} {run.conclusion} {run.url}")
    if workflow == GATE:
        _report(sha, verdict([run]), [run])
    else:
        _report_suite(sha, run, jobs, partial)


def main(arguments: list[str]) -> int:
    if arguments[:1] == ["report"] and "--sha" in arguments and "--this-run" in arguments:
        report(arguments[arguments.index("--sha") + 1], arguments[arguments.index("--this-run") + 1])
        return 0
    if arguments[:1] != ["check"]:
        raise SystemExit("usage: main_macos_green.py check [--sha SHA] | report --sha SHA --this-run RUN_ID")
    sha: str = arguments[arguments.index("--sha") + 1] if "--sha" in arguments else _main_sha()
    runs: list[Run] = _runs(sha)
    for run in runs:
        print(f"{run.workflow}: {run.status} {run.conclusion} {run.url}")
    problems: list[str] = []
    for workflow in NIGHT_WORKFLOWS:
        chosen: dict[str, object] | None = night_run(_night_runs(workflow))
        problem: str = night_problem(workflow, chosen)
        print(problem or night_summary(workflow, chosen))
        if problem:
            problems.append(problem)
    said: Verdict = deploy_verdict(runs, problems)
    print(f"main {sha} on macOS: {said}")
    return {"green": 0, "red": 1, "pending": 2}[said]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
