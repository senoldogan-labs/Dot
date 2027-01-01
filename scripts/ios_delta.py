"""Which files a pull request's iPhone selection reads: what changed since its last verified head, or its whole diff
(item 3456).

ios.yml's `select` job pipes the pull request's whole diff (the merge it checks against main, first parent) through
this script and the result into scripts/ui_ci.py `ios`, which says whether the files compile the app. There are two
paths, and the job's log names the one it took:

- Since the verified head. The newest earlier run of ios.yml for the same branch that succeeded and whose `build` job
  passed names a head whose iPhone parts passed (:func:`verified_base`; a draft's or a fork's run builds nothing and is
  never one). When the new head descends from it (GitHub's compare says `ahead` or `identical`: :func:`descends`), the
  files are those of `git diff --name-only --no-renames <verified head> <new head>` (the pull request's own commits
  since, the merge resolution and everything main brought in; a rename counts both names) that the whole diff holds
  too (:func:`choose`). A file main changed and the pull request does not is left to main's own runs, as
  scripts/merge_pr.py merges without an update when main moved under none of the pull request's files (item 945).
  Measured on 2026-12-18: the delta of three phone PRs brought in 319 to 381 files of main and selected as many parts
  as the whole diff; the shared files alone selected none for #2452 (five parts before) and four of five for #2675. A
  merge of main that changed only Markdown, or only files no part reads, then runs no iPhone job, and the gate still
  checks every file on Linux. The files come from git, not from the compare, which lists 300 at most.
- The whole diff, as before item 3456: when no earlier run of the branch was verified, or when the head was rebased
  or force-pushed (the compare says `diverged` or `behind`).

What the first path gives up, and why it is accepted, is in roadmap/3456.md: a part the pull request reached is not run
again against main's newer code in other files when the mapping misses a dependency. The mapping, main's own runs of
ios.yml after each landing (`engine` and `build`, unless the pull request's runs passed them over the very same files,
scripts/built_tree.py) and the whole suite each night are what still catch it.

Main's copy decides, as ui_ci.py's does. Stdlib only: the select job installs nothing. Runs in the job's checkout (the
merge, its second parent the new head). Reads ``GITHUB_TOKEN`` (the job's read-only token), ``REPO``, ``BRANCH``,
``HEAD_SHA`` and ``RUN_ID`` (this run, never its own base); prints the chosen paths on stdout and the path it took on
stderr.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

# The earlier green runs looked at, newest first.
RUNS_LOOKED_AT: int = 20
_ATTEMPTS: int = 4
_DESCENDS: frozenset[str] = frozenset({"ahead", "identical"})


@dataclass(frozen=True)
class Run:
    """An earlier successful run of ios.yml: its id, the pull request head it checked, and its jobs' conclusions."""

    run_id: int
    head_sha: str
    jobs: dict[str, str]


def verified_base(runs: list[Run]) -> str | None:
    """The head of the newest run (``runs`` newest first, each a success) whose `build` passed, or ``None``."""
    for run in runs:
        if run.jobs.get("build") == "success":
            return run.head_sha
    return None


def descends(compare: dict[str, object]) -> bool:
    """Whether GitHub's compare of the verified head with the new one says the new head descends from it."""
    return compare.get("status") in _DESCENDS


def choose(whole: list[str], delta: list[str] | None) -> list[str]:
    """The files the selection reads: those of the delta the whole diff holds too, or the whole diff without a delta.
    A delta that changes what the checks are (a workflow, a script of theirs) says that the verified head passed other
    ones, and is none."""
    if delta is None or any(path.startswith((".github/", "scripts/")) for path in delta):
        return whole
    held: frozenset[str] = frozenset(whole)
    return [path for path in delta if path in held]


def _get(url: str, token: str) -> object:
    """One GitHub API call, retried with backoff; the last error is raised with the URL and the response."""
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    )
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            body: str = error.read().decode("utf-8", "replace")[:500]
            print(f"warning: GET {url} attempt {attempt}: HTTP {error.code}: {body}", file=sys.stderr)
            if attempt == _ATTEMPTS:
                raise RuntimeError(f"GET {url}: HTTP {error.code}: {body}") from error
        except urllib.error.URLError as error:
            print(f"warning: GET {url} attempt {attempt}: {error.reason}", file=sys.stderr)
            if attempt == _ATTEMPTS:
                raise
        time.sleep(2**attempt)
    raise AssertionError("unreachable")


def _runs(api: str, token: str, branch: str, current: int) -> list[Run]:
    listed = _get(
        f"{api}/actions/workflows/ios.yml/runs?event=pull_request&status=success&per_page={RUNS_LOOKED_AT}"
        f"&branch={urllib.parse.quote(branch, safe='')}",
        token,
    )
    if not isinstance(listed, dict) or not isinstance(listed.get("workflow_runs"), list):
        raise ValueError(f"the runs of ios.yml for {branch} are not a list: {listed!r}"[:500])
    runs: list[Run] = []
    for entry in listed["workflow_runs"]:
        if entry["id"] == current:
            continue
        jobs = _get(f"{api}/actions/runs/{entry['id']}/jobs?per_page=100", token)
        if not isinstance(jobs, dict) or not isinstance(jobs.get("jobs"), list):
            raise ValueError(f"the jobs of run {entry['id']} are not a list: {jobs!r}"[:500])
        conclusions: dict[str, str] = {job["name"]: job["conclusion"] or "" for job in jobs["jobs"]}
        runs.append(Run(run_id=int(entry["id"]), head_sha=str(entry["head_sha"]), jobs=conclusions))
        if conclusions.get("build") == "success":
            break
    return runs


def _git(arguments: list[str]) -> str:
    done = subprocess.run(["git", *arguments], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(arguments)} exit {done.returncode}: {done.stderr.strip()}")
    return done.stdout


def _changed_since(base: str, head: str) -> list[str]:
    """`git diff --name-only --no-renames base head`, after fetching the two commits: a name diff reads their trees.
    With ``-z``, as git puts a name with a letter beyond ASCII in quotes otherwise."""
    _git(["fetch", "--quiet", "--no-tags", "--depth=1", "origin", base, head])
    return [name for name in _git(["diff", "--name-only", "--no-renames", "-z", base, head]).split("\0") if name]


def main() -> None:
    whole: list[str] = [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
    token: str = os.environ["GITHUB_TOKEN"]
    api: str = f"https://api.github.com/repos/{os.environ['REPO']}"
    head: str = os.environ["HEAD_SHA"]
    base: str | None = verified_base(_runs(api, token, os.environ["BRANCH"], int(os.environ["RUN_ID"])))
    delta: list[str] | None = None
    if base is None:
        print("whole diff: no earlier run of this branch passed ios.yml with a build", file=sys.stderr)
    else:
        compare = _get(f"{api}/compare/{base}...{head}?per_page=1", token)
        if not isinstance(compare, dict):
            raise ValueError(f"the compare of {base}...{head} is not an object: {compare!r}"[:500])
        if descends(compare):
            delta = _changed_since(base, head)
            shared: int = len(choose(whole, delta))
            print(f"since the verified head {base}: {len(delta)} files changed, {shared} of them in the whole diff "
                  f"of {len(whole)}", file=sys.stderr)  # fmt: skip
        else:
            print(f"whole diff: {head} does not descend from the verified head {base} ({compare.get('status')})",
                  file=sys.stderr)  # fmt: skip
    sys.stdout.write("".join(f"{path}\n" for path in choose(whole, delta)))


if __name__ == "__main__":
    main()
