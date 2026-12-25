"""Whether a push to main has to build the iPhone app and test its engine again (item 4173).

A pull request's run checks the merge of its head into main, and main often gets exactly those files: the push's commit
then has the same git tree. GitHub's API does not say afterwards which merge a run checked (a run names the pull
request's head), so ios.yml's `build` and the gate's `engine` job leave it, as an artifact named ``checked-tree-<tree>``
of their own checkout. ios.yml's `select` job asks on a push, and only then:

- the pushed commit's tree, and the one pull request merged to main as that commit;
- the pull request runs of ios.yml and gate.yml for that pull request's head that left the record of that tree;
- `build` is not needed when a job `build` of such a run ended in success, `engine` when a job `engine` of the gate did
  with the engine's own tests run and passed (the job is green too when it ran Dot Pair's tests alone). DotLook's stand
  aside in it when the pull request changed nothing of DotLook (item 4239), and the push then has nothing of it either.
  A run of the same tree that ended otherwise (but skipped or cancelled, which say nothing) makes it needed again.

Whatever cannot be told (no pull request or two, no record, an API that fails) is needed. Stdlib only: the select job
installs nothing. Reads ``GITHUB_TOKEN`` (the job's read-only token), ``REPO`` and ``SHA``; prints ``build=true|false``
and ``engine=true|false`` on stdout (the step's outputs) and what it matched, or why nothing, on stderr.
"""

import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

RECORD_PREFIX: str = "checked-tree-"
IOS: str = ".github/workflows/ios.yml"
GATE: str = ".github/workflows/gate.yml"
# The steps of the gate's `engine` job that test what ios.yml's `engine` job tests (a unit test holds them to it).
ENGINE_STEP: str = "swift test"
LOOK_STEP: str = "swift test (DotLook)"
# How a job ends without saying anything of the files it checked.
_SILENT: frozenset[str] = frozenset({"", "skipped", "cancelled"})
_ATTEMPTS: int = 4


@dataclass(frozen=True)
class Job:
    """A job of a run: its name, how it ended ("" while it has not) and how each of its steps did."""

    name: str
    conclusion: str
    steps: dict[str, str]


@dataclass(frozen=True)
class Run:
    """A pull request's run that left the record of the pushed tree."""

    run_id: int
    jobs: tuple[Job, ...]


@dataclass(frozen=True)
class Answer:
    """Whether the push has to do the work itself, and why."""

    needed: bool
    why: str


def _object(value: object, what: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"{what} is not an object: {value!r}"[:500])
    return value


def _array(value: object, what: str) -> list[object]:
    if not isinstance(value, list):
        raise ValueError(f"{what} is not a list: {value!r}"[:500])
    return value


def _text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{what} is not a text: {value!r}"[:500])
    return value


def _number(value: object, what: str) -> int:
    if not isinstance(value, int):
        raise ValueError(f"{what} is not a number: {value!r}"[:500])
    return value


def _ended(value: object, what: str) -> str:
    """A conclusion, "" for the null of what has not ended."""
    return "" if value is None else _text(value, what)


def tree_of(commit: object) -> str:
    """The tree of GitHub's answer for a git commit."""
    return _text(_object(_object(commit, "the commit").get("tree"), "its tree").get("sha"), "its tree's sha")


def merged_heads(pulls: object, sha: str) -> list[str]:
    """The heads of the pull requests of GitHub's answer for the commit ``sha`` that were merged to main as it."""
    heads: list[str] = []
    for entry in _array(pulls, "the commit's pull requests"):
        pull: dict[str, object] = _object(entry, "a pull request")
        base: object = _object(pull.get("base"), "its base").get("ref")
        if pull.get("merged_at") is None or base != "main" or pull.get("merge_commit_sha") != sha:
            continue
        heads.append(_text(_object(pull.get("head"), "its head").get("sha"), "its head's sha"))
    return heads


def run_ids(listed: object, workflow: str) -> list[int]:
    """The ids of the runs of ``workflow`` in GitHub's list of runs."""
    found: list[int] = []
    for entry in _array(_object(listed, "the runs").get("workflow_runs"), "the runs"):
        run: dict[str, object] = _object(entry, "a run")
        if _text(run.get("path"), "a run's path").split("@")[0] == workflow:
            found.append(_number(run.get("id"), "a run's id"))
    return found


def has_record(listed: object) -> bool:
    """Whether GitHub's list of a run's artifacts of one name holds one."""
    return bool(_array(_object(listed, "the artifacts").get("artifacts"), "the artifacts"))


def jobs_of(listed: object) -> tuple[Job, ...]:
    """The jobs of GitHub's list of a run's jobs."""
    jobs: list[Job] = []
    for entry in _array(_object(listed, "the jobs").get("jobs"), "the jobs"):
        job: dict[str, object] = _object(entry, "a job")
        steps: dict[str, str] = {}
        for found in _array(job.get("steps"), "a job's steps"):
            step: dict[str, object] = _object(found, "a step")
            steps[_text(step.get("name"), "a step's name")] = _ended(step.get("conclusion"), "a step's conclusion")
        name: str = _text(job.get("name"), "a job's name")
        jobs.append(Job(name=name, conclusion=_ended(job.get("conclusion"), "a job's conclusion"), steps=steps))
    return tuple(jobs)


def build_ended(run: Run) -> list[tuple[int, str]]:
    """How the app's build of an ios.yml run ended."""
    return [(run.run_id, job.conclusion) for job in run.jobs if job.name == "build"]


def engine_ended(run: Run) -> list[tuple[int, str]]:
    """How the engine's tests of a gate run ended: a green job that did not run them skipped them."""
    ended: list[tuple[int, str]] = []
    for job in run.jobs:
        if job.name != "engine":
            continue
        tested: bool = job.steps.get(ENGINE_STEP) == "success" and job.steps.get(LOOK_STEP) in ("success", "skipped")
        ended.append((run.run_id, "skipped" if job.conclusion == "success" and not tested else job.conclusion))
    return ended


def answer(ended: list[tuple[int, str]], tree: str) -> Answer:
    """Needed unless a run over ``tree`` passed the job and none ended otherwise (``ended``: run id and conclusion)."""
    said: list[tuple[int, str]] = [(run_id, how) for run_id, how in ended if how not in _SILENT]
    if not said:
        return Answer(needed=True, why=f"no pull request run passed it over the tree {tree}")
    for run_id, how in said:
        if how != "success":
            return Answer(needed=True, why=f"run {run_id} over the tree {tree} ended {how}")
    return Answer(needed=False, why=f"run {said[0][0]} passed it over the tree {tree}")


def outputs(build: Answer, engine: Answer) -> str:
    """The step's outputs."""
    return f"build={str(build.needed).lower()}\nengine={str(engine.needed).lower()}\n"


def _get(url: str, token: str) -> object:
    """One GitHub API call, retried with backoff; the last error is raised with the URL and the response."""
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    )
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            problem: str = f"HTTP {error.code}: {error.read().decode('utf-8', 'replace')[:500]}"
        except (OSError, http.client.HTTPException) as error:
            problem = repr(error)
        print(f"warning: GET {url} attempt {attempt}: {problem}", file=sys.stderr)
        if attempt < _ATTEMPTS:
            time.sleep(2**attempt)
    raise RuntimeError(f"GET {url}: {problem}")


def _recorded(api: str, token: str, ids: list[int], tree: str) -> list[Run]:
    """The runs of ``ids`` that left the record of ``tree``, with their jobs."""
    runs: list[Run] = []
    for run_id in ids:
        if has_record(_get(f"{api}/actions/runs/{run_id}/artifacts?name={RECORD_PREFIX}{tree}", token)):
            jobs: tuple[Job, ...] = jobs_of(_get(f"{api}/actions/runs/{run_id}/jobs?per_page=100", token))
            runs.append(Run(run_id=run_id, jobs=jobs))
    return runs


def ask(api: str, token: str, sha: str) -> tuple[Answer, Answer]:
    """The answers for the build and the engine of the push of ``sha``."""
    tree: str = tree_of(_get(f"{api}/git/commits/{sha}", token))
    heads: list[str] = merged_heads(_get(f"{api}/commits/{sha}/pulls?per_page=100", token), sha)
    if len(heads) != 1:
        none = Answer(needed=True, why=f"{len(heads)} pull requests were merged to main as {sha}, not one")
        return none, none
    listed: object = _get(f"{api}/actions/runs?head_sha={heads[0]}&event=pull_request&per_page=100", token)
    builds: list[Run] = _recorded(api, token, run_ids(listed, IOS), tree)
    gates: list[Run] = _recorded(api, token, run_ids(listed, GATE), tree)
    return (
        answer([ended for run in builds for ended in build_ended(run)], tree),
        answer([ended for run in gates for ended in engine_ended(run)], tree),
    )


def main() -> None:
    token: str = os.environ["GITHUB_TOKEN"]
    api: str = f"https://api.github.com/repos/{os.environ['REPO']}"
    sha: str = os.environ["SHA"]
    try:
        build, engine = ask(api, token, sha)
    except (RuntimeError, ValueError) as error:
        build = engine = Answer(needed=True, why=f"GitHub could not be asked: {error}")
    for name, said in (("build", build), ("engine", engine)):
        print(f"{name}: {'run it' if said.needed else 'not again'}: {said.why}", file=sys.stderr)
    sys.stdout.write(outputs(build, engine))


if __name__ == "__main__":
    main()
