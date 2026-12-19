"""Portable checks of the opt-in fixture benchmark. No macOS window is opened."""

import json
from pathlib import Path

import pytest

from dotagent.cli import build_parser, dispatch, parse_command
from dotagent.core.errors import DesktopError, DesktopPermissionError, EvalError, FailSafeTriggered, OwnerAtTheMac
from dotagent.evals import desktop_reference as ref
from dotagent.evals.perf.types import MacTask


async def test_cli_refuses_before_importing_native_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOT_DESKTOP_TESTS", raising=False)
    command = parse_command(build_parser(), ["eval", "desktop-speed", "--repeat", "20"])
    with pytest.raises(EvalError, match="DOT_DESKTOP_TESTS"):
        await dispatch(command)


def test_one_failed_sample_does_not_disappear_or_prevent_the_other_tasks(tmp_path: Path) -> None:
    calls: list[str] = []

    def drive(task: MacTask, log: Path) -> None:
        assert not log.exists()
        calls.append(task.id)
        if len(calls) == 1:
            raise DesktopError("fixture control did not respond", {"task": task.id})
        log.write_text(json.dumps({"event": "saved", **task.expected}) + "\n")

    rows = ref.measure(2, tmp_path, drive)
    assert [row.task for row in rows] == ["m06", "m07", "m08", "m09", "m10"]
    assert [(row.passed, row.total) for row in rows] == [(1, 2), (2, 2), (2, 2), (2, 2), (2, 2)]
    assert "fixture control did not respond" in rows[0].problems[0]
    assert len(calls) == 10


def test_a_successful_call_without_a_save_fails_the_task(tmp_path: Path) -> None:
    rows = ref.measure(1, tmp_path, lambda task, log: None)
    assert all(row.passed == 0 and row.total == 1 and row.problems for row in rows)


@pytest.mark.parametrize("fatal", [DesktopPermissionError, OwnerAtTheMac, FailSafeTriggered, EvalError])
def test_stop_permission_and_containment_abort_the_entire_set(tmp_path: Path, fatal: type[Exception]) -> None:
    attempts: list[str] = []

    def stopped(task: MacTask, log: Path) -> None:
        attempts.append(task.id)
        raise fatal("fixture stopped", {})

    with pytest.raises(fatal, match="fixture stopped"):
        ref.measure(2, tmp_path, stopped)
    assert attempts == ["m06"]


@pytest.mark.parametrize("actual,exited", [(23, False), (22, True)])
def test_wrong_or_exited_pid_is_never_an_action_target(actual: int, exited: bool) -> None:
    with pytest.raises(EvalError, match="fixture"):
        ref.require_fixture_pid(22, actual, exited)


@pytest.mark.parametrize(
    ("task", "variant", "name", "toggle", "increment", "count", "save"),
    [
        ("m06", "a", "Ayse Celik", "Enabled", "Increment", 2, "Save"),
        ("m07", "a", "Mert Kaya", "", "Increment", 3, "Save"),
        ("m08", "a", "Ayse Celik", "Enabled", "Increment", 2, "Save"),
        ("m09", "b", "Ayse Celik", "Active", "Add one", 2, "Apply"),
        ("m10", "b", "Mert Kaya", "", "Add one", 3, "Apply"),
    ],
)
def test_five_fixture_prescriptions(
    task: str, variant: str, name: str, toggle: str, increment: str, count: int, save: str
) -> None:
    steps = ref.form_steps(task, variant)
    assert steps[0] == ("AXTextField", "Name" if variant == "a" else "Full name", name)
    assert [step[1] for step in steps[1:]] == ([toggle] if toggle else []) + [increment] * count + [save]
    assert all(value is None for _, _, value in steps[1:])


@pytest.mark.parametrize(("task", "variant"), [("m01", "a"), ("m06", "b")])
def test_no_other_task_or_fixture_variant_can_drive_a_window(task: str, variant: str) -> None:
    with pytest.raises(EvalError, match="permitted"):
        ref.form_steps(task, variant)


def test_child_is_reaped_on_exc_and_after_bad_ready_pid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    from dotagent.evals.perf import play

    fixture = tmp_path / "fake_fixture.py"
    fixture.write_text(
        "import json, os, sys, time\n"
        "with open(sys.argv[1], 'w') as f:\n"
        " f.write(json.dumps(dict(event='ready',pid=os.getpid()+(sys.argv[2]=='b'),variant=sys.argv[2]))+'\\n')\n"
        "time.sleep(30)\n"
    )
    monkeypatch.setattr(play, "_WINDOW_APP", fixture)
    for variant, error in (("a", ValueError), ("b", EvalError)):
        log = tmp_path / variant
        with pytest.raises(error), play.window_process(variant, log) as (process, info):
            assert process.pid == info.pid
            raise ValueError("simulated failed workflow")
        child = json.loads(log.read_text())["pid"] - int(variant == "b")
        with pytest.raises(ChildProcessError):
            os.waitpid(child, os.WNOHANG)


@pytest.mark.parametrize(("drop_save", "expected_code"), [(False, 0), (True, 1)])
async def test_cli_measures_the_saved_form_not_the_call(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], drop_save: bool, expected_code: int
) -> None:
    import sys
    from types import SimpleNamespace

    def inert_window(task: MacTask, log: Path) -> None:
        name, enabled, count = "", False, 0
        for role, label, value in ref.form_steps(task.id, task.variant):
            if role == "AXTextField" and value is not None:
                name = value
            elif role == "AXCheckBox":
                enabled = not enabled
            elif label in {"Increment", "Add one"}:
                count += 1
            elif not drop_save:
                log.write_text(json.dumps(dict(event="saved", name=name, enabled=enabled, count=count)) + "\n")

    monkeypatch.setenv("DOT_DESKTOP_TESTS", "1")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setitem(
        sys.modules, "dotagent.evals.desktop_reference_mac", SimpleNamespace(fixture_driver=lambda: inert_window)
    )
    assert await dispatch(parse_command(build_parser(), ["eval", "desktop-speed", "--repeat", "2"])) == expected_code
    output = capsys.readouterr().out
    assert output.count("/2 (0.0%)" if drop_save else "/2 (100.0%)") == 5
    assert output.count("p95 ") == 5
