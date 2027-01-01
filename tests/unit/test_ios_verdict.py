"""ios.yml's one verdict: a run is green only when each job of its own event passed."""

import subprocess
from pathlib import Path

import yaml

_WORKFLOW: Path = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ios.yml"


def test_batch_and_night_require_their_own_jobs() -> None:
    jobs = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    verdict: str = jobs["ios"]["steps"][0]["run"]
    for event, required in (
        ("repository_dispatch", ("BUILD", "BATCH")),
        ("schedule", ("ENGINE", "BUILD", "TESTS", "WALKS", "E2E")),
        ("workflow_dispatch", ("ENGINE", "BUILD", "TESTS", "WALKS", "E2E")),
        ("push", ("ENGINE", "BUILD")),
    ):
        names = ("ENGINE", "BUILD", "TESTS", "WALKS", "BATCH", "E2E")
        results = {job: "success" if job in required else "skipped" for job in names}
        env = {**results, "SPLIT": "true", "EVENT": event, "FULL": "true" if "E2E" in required else "false"}
        subprocess.run(["/bin/bash", "-ec", verdict], env=env, check=True)
        if "WALKS" in required:
            subprocess.run(["/bin/bash", "-ec", verdict], env={**env, "SPLIT": "false", "WALKS": "skipped"}, check=True)
        for job in required:
            missing = subprocess.run(["/bin/bash", "-ec", verdict], env={**env, job: "skipped"}, check=False)
            assert missing.returncode != 0, (event, job)
    # A night before which nothing changed runs nothing, and only then is that green.
    rested = {
        **dict.fromkeys(names, "skipped"),
        "SPLIT": "false",
        "EVENT": "schedule",
        "FULL": "true",
        "MOVED": "false",
    }
    subprocess.run(["/bin/bash", "-ec", verdict], env=rested, check=True)
    for changed in ({"MOVED": "true"}, {"MOVED": ""}, {"BUILD": "failure"}):
        assert subprocess.run(["/bin/bash", "-ec", verdict], env={**rested, **changed}, check=False).returncode != 0
