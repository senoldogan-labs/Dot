"""The dependency audit (item 3464): every week, on demand, and on a pull request that changes a lockfile, the
locked Python, npm and Rust packages are checked against the public advisories. Read from the workflow file
itself, so an edit that drops a lockfile, a job or the read-only token is caught before it lands. No pull
request waits on this workflow: the gate's `ci` is the required check, so a path-filtered trigger leaves
nothing pending on a pull request that changes no lockfile."""

from pathlib import Path

import yaml

from dotagent.core.types import JsonObject

_WORKFLOWS: Path = Path(__file__).resolve().parents[2] / ".github" / "workflows"

_LOCKFILES = [
    "uv.lock",
    "package-lock.json",
    "desktop/package-lock.json",
    "desktop/src-tauri/Cargo.lock",
]


def _audit() -> JsonObject:
    loaded: object = yaml.safe_load((_WORKFLOWS / "audit.yml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _jobs(audit: JsonObject) -> dict[str, JsonObject]:
    jobs = audit["jobs"]
    assert isinstance(jobs, dict)
    return {str(name): job for name, job in jobs.items() if isinstance(job, dict)}


def _commands(job: JsonObject) -> list[str]:
    steps = job["steps"]
    assert isinstance(steps, list)
    return [str(step["run"]) for step in steps if isinstance(step, dict) and "run" in step]


def test_the_audit_runs_on_a_pull_request_that_changes_a_lockfile() -> None:
    audit = _audit()
    # The jobs only read the code, on a fork's pull request too: the token can do nothing more.
    assert audit["permissions"] == {"contents": "read"}
    triggers = audit[True]
    assert isinstance(triggers, dict)
    assert triggers["schedule"] == [{"cron": "17 6 * * 1"}]
    assert "workflow_dispatch" in triggers
    # Every lockfile, and the workflow itself, so a change to the audit is audited by it.
    assert triggers["pull_request"] == {"paths": [*_LOCKFILES, ".github/workflows/audit.yml"]}
    # A newer push stops the older pull-request run; the week's run is never cancelled by one.
    assert audit["concurrency"] == {
        "group": "audit-${{ github.ref }}",
        "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
    }


def test_every_ecosystem_is_audited_and_no_pull_request_spends_a_mac() -> None:
    jobs = _jobs(_audit())
    assert set(jobs) == {"python", "npm", "rust"}
    # The week's Python audit stays on macOS, where the macOS-only dependencies are audited too; a pull
    # request's runs on Linux, which audits everything but those, and the week catches the rest.
    python_runner = "${{ github.event_name == 'pull_request' && 'ubuntu-latest' || 'macos-latest' }}"
    assert jobs["python"]["runs-on"] == python_runner
    assert any("pip-audit" in command for command in _commands(jobs["python"]))
    assert jobs["rust"]["runs-on"] == "ubuntu-latest"
    assert "cargo audit" in _commands(jobs["rust"])
    # Both npm lockfiles, as locked and installing nothing; a high or critical advisory fails, so a low one in a
    # build tool does not turn every lockfile change red. The desktop lock is audited even when the root one fails.
    assert jobs["npm"]["runs-on"] == "ubuntu-latest"
    steps = jobs["npm"]["steps"]
    assert isinstance(steps, list)
    audits = [
        step
        for step in steps
        if isinstance(step, dict) and step.get("run") == "npm audit --package-lock-only --audit-level=high"
    ]
    assert [step.get("working-directory") for step in audits] == [None, "desktop"]
    assert audits[1]["if"] == "${{ !cancelled() }}"
    # No job leaves the checkout's token in .git/config (item 487).
    for job in jobs.values():
        job_steps = job["steps"]
        assert isinstance(job_steps, list)
        checkouts = [step for step in job_steps if isinstance(step, dict) and "checkout@" in str(step.get("uses", ""))]
        assert checkouts and all(step["with"]["persist-credentials"] is False for step in checkouts)
