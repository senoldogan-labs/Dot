"""The prepare action is read from the job's own checkout (item 4270), which zizmor is told to let be."""

from pathlib import Path

import yaml

_WORKFLOWS: Path = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def test_every_job_that_prepares_checks_its_commit_out_just_before() -> None:
    """Nothing but the pinned checkout of the run's own commit, with no other ref, repository or folder and no
    credentials left behind, may stand before the action."""
    prepares: int = 0
    for path in sorted(_WORKFLOWS.glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            steps: list[dict[str, object]] = job.get("steps", [])
            for index, step in enumerate(steps):
                if not str(step.get("uses", "")).endswith("/.github/actions/prepare"):
                    continue
                prepares += 1
                assert step["uses"] == "./.github/actions/prepare", f"{path.name}:{name}"
                assert index == 1 and str(steps[0].get("uses")).startswith("actions/checkout@"), f"{path.name}:{name}"
                assert steps[0].get("with") == {"persist-credentials": False}, f"{path.name}:{name}"
    assert prepares > 0
