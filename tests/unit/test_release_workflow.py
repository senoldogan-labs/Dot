"""The release publishes only what the gate passed again (item 457): the publish job needs the tag's job and the gate's,
keeps the environment the PyPI publisher names, and is the only job with an identity token; the gate can be called.
The gate runs no browser test: every browser test runs at night and on demand (item 2723). Read from the workflow
files themselves, so an edit that drops one is caught before a tag is pushed."""

import re
from pathlib import Path

import yaml

from dotagent.core.types import JsonObject

_WORKFLOWS: Path = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _workflow(name: str) -> JsonObject:
    loaded: object = yaml.safe_load((_WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict), name
    return loaded


def test_nothing_is_published_unless_the_tag_and_the_gate_passed() -> None:
    release: JsonObject = _workflow("release.yml")
    # The workflow's own permissions read the code and nothing else, so no job takes an identity token from them.
    assert release["permissions"] == {"contents": "read"}
    jobs = release["jobs"]
    assert isinstance(jobs, dict)
    # A job's permissions are a list of what it may do, never all of it ("write-all").
    assert all(isinstance(job.get("permissions", {}), dict) for job in jobs.values() if isinstance(job, dict))
    publish = jobs["publish"]
    assert isinstance(publish, dict)
    assert set(publish["needs"]) == {"tag", "gate", "build"}
    build = jobs["build"]
    assert isinstance(build, dict) and set(build["needs"]) == {"tag", "gate"}
    assert "permissions" not in build
    commands = "\n".join(str(step.get("run", "")) for step in build["steps"])
    assert commands.strip() == "uv build"
    assert [step["run"] for step in publish["steps"] if "run" in step] == ["uv publish --trusted-publishing always"]
    assert any(step.get("with", {}).get("name") == "python-distributions" for step in publish["steps"])
    assert publish["environment"] == "pypi"
    assert jobs["gate"] == {"needs": "tag", "uses": "./.github/workflows/gate.yml"}
    # The release starts from the push of its tag, and the called gate sees that push as its own event: only main's ref
    # is read by the `changes` job (item 1886), so a release's decision is not made and every job runs. The gate has no
    # browser job: the browser suite runs at night (item 2723).
    gate_jobs = _workflow("gate.yml")["jobs"]
    assert isinstance(gate_jobs, dict)
    assert not [name for name in gate_jobs if name.startswith("browser")]
    assert '-m "browser' not in (_WORKFLOWS / "gate.yml").read_text(encoding="utf-8")
    changes_if = str(gate_jobs["changes"].get("if", ""))
    assert (
        "(github.event_name == 'pull_request' || github.event_name == 'merge_group' "
        "|| github.event_name == 'push' && github.ref == 'refs/heads/main')" in changes_if
    )
    release_triggers = _workflow("release.yml")[True]
    assert isinstance(release_triggers, dict)
    assert release_triggers["push"] == {"tags": ["v*"]}
    # The checks that do not import PyObjC run on Linux; the tests stay on macOS. `ci` is what a required check can
    # name, because a skipped job reports no check of its own.
    assert gate_jobs["checks"]["runs-on"] == "ubuntu-latest"
    # The first macOS part is Dot's own Mac on main alone and GitHub's runner for a release and a branch (item 3838).
    assert " ".join(gate_jobs["gate"]["runs-on"].split()) == (
        "${{ vars.DOT_MACS == 'true' && github.ref == 'refs/heads/main' "
        """&& fromJSON('["self-hosted","macOS","ARM64","dot-mac-main"]') || 'macos-26-intel' }}"""
    )
    assert gate_jobs["ci"]["runs-on"] == "ubuntu-latest"
    assert gate_jobs["ci"]["if"] == "always()"
    assert set(gate_jobs["ci"]["needs"]) == {
        "prose",
        "guards",
        "fast-lane",
        "checks",
        "plan",
        "tests",
        "gate",
        "smoke",
        "zizmor",
        "engine",
    }
    # The checks no model is asked for (item 2100) run on every pull request, prose alone included.
    assert gate_jobs["guards"]["if"] == "github.event_name == 'pull_request'"
    assert "needs" not in gate_jobs["guards"]
    assert not any("ruff " in str(step.get("run", "")) for step in gate_jobs["gate"]["steps"])
    assert any("ruff format" in str(step.get("run", "")) for step in gate_jobs["checks"]["steps"])
    assert any("theme_palettes.test.mjs" in str(step.get("run", "")) for step in gate_jobs["checks"]["steps"])
    assert any("phonechrome.test.mjs" in str(step.get("run", "")) for step in gate_jobs["checks"]["steps"])
    # And both halves of the smoke tests (item 944), each on its own runner: never on a pull request (item 1886), and
    # on a push to main only when its files can affect them (`changes`, its python answer, scripts/python_ci.py); a
    # decision that failed or was not made runs them, so a release runs them. `checks` (Linux) still skips a pull
    # request that changes prose alone: the `prose` job tells it, and a required check that a path filter skips would
    # never be reported at all.
    prose_skip = (
        "${{ !cancelled() && (github.event_name != 'pull_request' || needs.prose.outputs.prose_only != 'true') }}"
    )
    python_skip = (
        "${{ !cancelled() && github.event_name != 'pull_request' && "
        "(needs.changes.result != 'success' || needs.changes.outputs.python == 'true') }}"
    )
    assert gate_jobs["smoke"]["if"] == python_skip
    # `checks` also stays out of the fast lane of a small fix of a red main (the owner's decision of 2026-12-06).
    assert gate_jobs["checks"]["if"] == (
        "${{ !cancelled() && (github.event_name != 'pull_request' || "
        "needs.prose.outputs.prose_only != 'true' && needs.fast-lane.outputs.fast != 'true') }}"
    )
    assert prose_skip != gate_jobs["checks"]["if"]
    assert gate_jobs["gate"]["if"] == python_skip
    assert gate_jobs["prose"]["if"] == "github.event_name == 'pull_request'"
    assert gate_jobs["prose"]["outputs"]["prose_only"] == "${{ steps.decide.outputs.prose_only }}"
    assert not _workflow("gate.yml")[True]["pull_request"]
    halves = [
        step
        for job in (gate_jobs["gate"], gate_jobs["smoke"])
        for step in job["steps"]
        if "--part " in str(step.get("run", ""))
    ]
    dealt: list[str] = [re.findall(r"--part (\S+)", str(step["run"]))[0] for step in halves]
    # The two jobs together run every part once.
    [count] = {text.split("/")[1] for text in dealt}
    parts: list[str] = sorted(part for text in dealt for part in text.split("/")[0].split(","))
    assert len(halves) == 2 and parts == [str(part) for part in range(1, int(count) + 1)]
    assert all("if" not in step and "continue-on-error" not in step for step in halves)
    tokened: list[str] = [
        name
        for name, job in jobs.items()
        if isinstance(job, dict) and isinstance(job.get("permissions"), dict) and "id-token" in job["permissions"]
    ]
    assert tokened == ["publish"]
    steps = jobs["tag"]["steps"]
    assert any("merge-base --is-ancestor" in str(step.get("run", "")) for step in steps)
    # The remote-tracking branch by its full name, so that a tag called origin/main cannot stand for it.
    assert any("refs/remotes/origin/main" in str(step.get("run", "")) for step in steps)


def test_the_gate_can_be_called_and_runs_as_before_on_changes_and_on_main() -> None:
    # PyYAML reads the key ``on`` as True.
    triggers = _workflow("gate.yml")[True]
    assert isinstance(triggers, dict)
    assert "workflow_call" in triggers and "pull_request" in triggers and "push" in triggers
    browser = _workflow("browser.yml")[True]
    assert isinstance(browser, dict)
    assert set(browser) == {"workflow_dispatch", "schedule"}


def test_ci_waits_for_zizmor_of_a_pull_request() -> None:
    # Item 1189: a pull request runs it from the gate, never from a path filter of its own, so that `ci`, which main's
    # protection requires and Dependabot's merges wait for (dependabot-merge.yml), is red when it is.
    gate_jobs = _workflow("gate.yml")["jobs"]
    assert isinstance(gate_jobs, dict)
    zizmor = gate_jobs["zizmor"]
    assert zizmor["uses"] == "$/.github/workflows/zizmor.yml"
    condition = str(zizmor["if"])
    assert "github.event_name == 'pull_request'" in condition
    assert "needs.changes.result != 'success'" in condition
    assert "needs.changes.outputs.workflows == 'true'" in condition
    triggers = _workflow("zizmor.yml")[True]
    assert isinstance(triggers, dict)
    assert "workflow_call" in triggers and "pull_request" not in triggers


def test_only_dependabots_patch_and_minor_pull_requests_merge_by_themselves() -> None:
    # Item 1190: a major version waits for a person; one merge at a time, after main's gate passed on main's head as it
    # is, and main's gate is started after it, which a merge made with the workflow's token would not start.
    merge = _workflow("dependabot-merge.yml")
    assert merge["permissions"] == {}
    jobs = merge["jobs"]
    label = jobs["label"]
    assert "github.event.pull_request.user.login == 'dependabot[bot]'" in str(label["if"])
    # An earlier head's mark goes first, read as it is now, so a head whose metadata cannot be read stays unmarked; one
    # on hold is not marked, and the merge passes it over.
    assert "--remove-label dependabot-merge" in str(label["steps"][0]["run"])
    assert "gh pr view" in str(label["steps"][0]["run"])
    marking = [step for step in label["steps"] if "--add-label dependabot-merge" in str(step.get("run", ""))]
    assert len(marking) == 1
    assert set(re.findall(r"version-update:semver-\w+", str(marking[0]["if"]))) == {
        "version-update:semver-patch",
        "version-update:semver-minor",
    }
    job = jobs["merge"]
    assert job["concurrency"] == {"group": "dependabot-merge", "cancel-in-progress": False}
    script = "\n".join(str(step.get("run", "")) for step in job["steps"])
    assert '.author.login == "app/dependabot"' in script and 'select(.name == "ci")' in script
    assert 'index("dependabot-hold") | not' in script and "steps.labels.outputs.hold == 'false'" in str(
        marking[0]["if"]
    )
    assert script.count("gh pr merge") == 1 and "--match-head-commit" in script and "--auto" not in script
    # Main's gate on main's head must have passed; one that waits or runs is let finish first.
    assert script.index('select(.name == "ci")') < script.index('gh api "repos/$GH_REPO/commits/main"')
    assert script.index('any(.[]; .status != "completed")') < script.index("gh pr merge")
    assert ".headSha != $head" in script
    # Only the locks and manifests merge alone: pyproject.toml's dependencies are under "Always needs a human", and a
    # privileged workflow or a shared action waits for a person too (scripts/dependabot_merge.py, whose list
    # tests/unit/test_dependabot_merge.py feeds a release workflow, the merge workflow and a shared action).
    assert "python3 scripts/dependabot_merge.py" in script
    assert script.index("scripts/dependabot_merge.py") < script.index("gh pr merge")
    assert "allowed=" not in script
    assert script.index("gh pr merge") < script.rindex("gh workflow run gate.yml --ref main")
    # A warning of a retried call goes to stderr, out of the answer a caller reads into a variable.
    assert 'echo "::warning::gh failed (try $try): $*" >&2' in script
    triggers = _workflow("gate.yml")[True]
    assert isinstance(triggers, dict)
    assert "workflow_dispatch" in triggers


def test_the_linux_tests_run_in_the_plans_shards_on_non_prose_pull_requests_and_main() -> None:
    gate = _workflow("gate.yml")
    jobs = gate["jobs"]
    assert isinstance(jobs, dict)
    tests = jobs["tests"]
    assert tests["runs-on"] == "ubuntu-latest"
    assert tests["needs"] == ["prose", "fast-lane", "plan"]
    # Every event runs them, a pull request that changes prose alone excepted, and only when the plan holds a shard
    # (item 2740): a change no test reads starts no runner.
    assert tests["if"] == (
        "${{ !cancelled() && needs.plan.result == 'success' && needs.plan.outputs.shards != '0' "
        "&& (github.event_name != 'pull_request' || needs.prose.outputs.prose_only != 'true') }}"
    )
    assert "permissions" not in tests and gate["permissions"] == {"contents": "read"}
    assert tests["strategy"] == {"fail-fast": False, "matrix": "${{ fromJSON(needs.plan.outputs.matrix) }}"}
    # The plan reads main's copy of the selection for a pull request, so that a branch cannot narrow its own.
    plan_run = next(step["run"] for step in jobs["plan"]["steps"] if step.get("id") == "decide")
    assert "git show HEAD^1:scripts/test_impact.py" in plan_run
    command = next(step["run"] for step in tests["steps"] if step.get("name") == "Tests")
    assert '--linux-smoke -m "not live and not browser and not internet and not desktop and not hosted"' in command
    assert '-m "not live and not internet and not hosted"' in command
    assert '"tests/$SUITE" --files-from' in command
    # The matrix's values reach the shell through the step's environment alone.
    assert "${{" not in command
    assert "continue-on-error" not in tests and all("continue-on-error" not in step for step in tests["steps"])
    aggregate = jobs["ci"]["steps"][0]
    assert aggregate["env"]["PLAN"] == "${{ needs.plan.result }}"
    assert aggregate["env"]["TESTS"] == "${{ needs.tests.result }}"
    assert "PLAN TESTS" in aggregate["run"].split("; do")[0]
