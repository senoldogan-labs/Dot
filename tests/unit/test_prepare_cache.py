"""The prepare action saves no cache in a pull request's run. A cache saved there is scoped to that pull request, so
no other run restores it; saving it cost every macOS smoke job on Dot's own Mac about 47 of its 180 seconds and kept
the repository over its cache quota (found in dot-mac's job logs, 2026-12-17)."""

from pathlib import Path

import yaml

_ACTION: Path = Path(__file__).resolve().parents[2] / ".github" / "actions" / "prepare" / "action.yml"
_OUTSIDE_PRS: str = "github.event_name != 'pull_request'"


def _steps() -> list[dict[str, object]]:
    action: dict[str, dict[str, list[dict[str, object]]]] = yaml.safe_load(_ACTION.read_text(encoding="utf-8"))
    return action["runs"]["steps"]


def _uses(step: dict[str, object]) -> str:
    return str(step.get("uses", "")).split("@")[0]


def test_no_step_saves_a_cache_in_a_pull_request() -> None:
    steps = _steps()
    assert not [step for step in steps if _uses(step) == "actions/cache"], "use actions/cache/restore and /save"
    saves = [step for step in steps if _uses(step) == "actions/cache/save"]
    assert len(saves) == 2
    for step in saves:
        assert _OUTSIDE_PRS in str(step["if"]), step["name"]


def test_setup_uv_saves_its_cache_only_outside_pull_requests() -> None:
    (uv,) = [step for step in _steps() if _uses(step) == "astral-sh/setup-uv"]
    options = uv["with"]
    assert isinstance(options, dict)
    assert options["save-cache"] == "${{ " + _OUTSIDE_PRS + " }}"


def test_called_workflows_save_no_cache_in_pull_requests() -> None:
    root = _ACTION.parents[3]
    zizmor = yaml.safe_load((root / ".github" / "workflows" / "zizmor.yml").read_text(encoding="utf-8"))
    (zizmor_uv,) = [step for step in zizmor["jobs"]["zizmor"]["steps"] if _uses(step) == "astral-sh/setup-uv"]
    assert zizmor_uv["with"]["save-cache"] == "${{ " + _OUTSIDE_PRS + " }}"


def test_a_run_of_main_keeps_the_environment_the_macos_smoke_tests_of_a_pull_request_restore() -> None:
    folder = _ACTION.parents[3] / ".github" / "workflows"
    keeper = yaml.safe_load((folder / "intel-cache.yml").read_text(encoding="utf-8"))
    smoke = yaml.safe_load((folder / "smoke-macos.yml").read_text(encoding="utf-8"))
    machine: str = keeper["jobs"]["environment"]["runs-on"]
    assert f"'pull_request' && '{machine}'" in smoke["jobs"]["smoke"]["runs-on"]
    on = keeper[True]  # YAML 1.1 reads `on` as true.
    assert keeper["permissions"] == {"contents": "read"}
    for job in keeper["jobs"].values():
        assert job.get("permissions", {}) in ({}, {"contents": "read"}), "a cache job asks for more than contents: read"
    environment = keeper["jobs"]["environment"]
    assert "if" not in environment, "the environment job must run on its schedule"
    prepare = [step for step in environment["steps"] if step.get("uses") == "$/.github/actions/prepare"]
    assert len(prepare) == 1 and "if" not in prepare[0], "the cache job must run prepare, including on its schedule"
    assert any(event.get("cron") for event in on.get("schedule", [])), "the cache must be refreshed on a schedule"
    assert "pull_request" not in on
    assert {"uv.lock", "pyproject.toml"} <= set(on["push"]["paths"])
