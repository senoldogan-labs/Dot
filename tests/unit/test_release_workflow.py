"""The release publishes only what the gate passed again (item 457), from the one job with an identity token; the check
main's protection requires waits for every job of the gate; and only Dependabot's small updates merge by themselves."""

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
    assert release[True]["push"] == {"tags": ["v*"]}
    jobs = release["jobs"]
    assert jobs["gate"]["uses"] == "./.github/workflows/gate.yml"
    assert jobs["macos"]["uses"] == "./.github/workflows/smoke-macos.yml"
    # They may write main's issues, and nothing else of the repository.
    given = {**jobs["gate"]["permissions"], **jobs["macos"]["permissions"]}
    assert [right for right, level in given.items() if level != "read"] == ["issues"]
    publish, build = jobs["publish"], jobs["build"]
    assert set(publish["needs"]) == {"tag", "gate", "macos", "build"} and publish["environment"] == "pypi"
    assert set(build["needs"]) == {"tag", "gate", "macos"} and "permissions" not in build
    assert [step["run"].strip() for step in build["steps"] if "run" in step] == ["uv build"]
    assert [step["run"] for step in publish["steps"] if "run" in step] == ["uv publish --trusted-publishing always"]
    # A job's permissions are a list of what it may do, never all of it ("write-all").
    assert all(isinstance(job.get("permissions", {}), dict) for job in jobs.values())
    assert [name for name, job in jobs.items() if "id-token" in job.get("permissions", {})] == ["publish"]
    # The remote-tracking branch by its full name, so that a tag called origin/main cannot stand for it.
    checked: str = "\n".join(str(step.get("run", "")) for step in jobs["tag"]["steps"])
    assert "merge-base --is-ancestor" in checked and "refs/remotes/origin/main" in checked


def test_the_required_check_waits_for_every_job_of_the_gate() -> None:
    jobs = _workflow("gate.yml")["jobs"]
    # `changes` only chooses, and what it would have chosen runs when it fails; the map and the issue come after.
    assert set(jobs["ci"]["needs"]) == set(jobs) - {"ci", "changes", "impact-map", "main-health"}
    assert jobs["ci"]["if"] == "always()"
    # A map from a run with a failed shard left tests out of every pull request (item 3076).
    assert "needs.tests.result == 'success'" in jobs["impact-map"]["if"]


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
