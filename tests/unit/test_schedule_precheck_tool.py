"""The model's check for a schedule (item 2657): what `schedule_create` and `schedule_watch` take, and what they
refuse. A check is held to the API's rules: the plain file name of an executable in Dot's checks folder
(`check_name` and `ready_check`, through plans.py, which also keeps it to a repeating schedule and away from watched
sources).
"""

from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from dotagent.core.errors import PrecheckError, ToolInputError
from dotagent.policy.engine import rule_fits
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.store.models import Behavior, EventRecord, RuleRecord, ScheduleCommand
from dotagent.tools.schedule import ChangeArgs, CreateArgs, _change_tool, _create_tool, edited_plan, watch_edit

GOAL: str = "Tell me when the price falls below 90."
ID: str = "sch_1a2b3c4d5e"
CHECK: str = "price-drop.sh"


def test_create_refuses_a_check_on_a_one_time_schedule() -> None:
    with pytest.raises(ValidationError, match="repeating schedule"):
        CreateArgs.model_validate({"name": "Once", "goal": GOAL, "at": "2099-01-01T09:00", "precheck": "price-drop.sh"})


def test_create_refuses_a_check_beside_watched_sources() -> None:
    with pytest.raises(ValidationError, match="not both"):
        CreateArgs.model_validate(
            {"name": "Both", "goal": GOAL, "cron": "0 9 * * *", "watch": ["mail"], "precheck": "price-drop.sh"}
        )


def test_create_refuses_a_check_for_a_command_schedule() -> None:
    with pytest.raises(ValidationError, match="runs no check"):
        CreateArgs.model_validate(
            {"name": "Digest", "command": "./digest.sh", "cron": "0 9 * * *", "precheck": "price-drop.sh"}
        )


@pytest.mark.parametrize("name", ["../price.sh", "/tmp/price.sh", ".hidden", "with space.sh", "a" * 81])
def test_a_check_is_a_plain_file_name_in_the_checks_folder(name: str) -> None:
    with pytest.raises(ValidationError, match="file name"):
        CreateArgs.model_validate({"name": "Price", "goal": GOAL, "cron": "0 9 * * *", "precheck": name})


def test_watch_takes_a_check_and_leaves_watched_sources_alone() -> None:
    args: ChangeArgs = ChangeArgs.model_validate({"schedule_id": ID, "precheck": "price-drop.sh"})
    assert args.precheck == "price-drop.sh"
    assert args.watch is None
    assert "watch" not in args.model_fields_set
    cleared: ChangeArgs = ChangeArgs.model_validate({"schedule_id": ID, "precheck": None})
    assert "precheck" in cleared.model_fields_set and cleared.precheck is None
    sources: ChangeArgs = ChangeArgs.model_validate({"schedule_id": ID, "watch": ["mail"]})
    assert sources.watch == ["mail"]
    assert "precheck" not in sources.model_fields_set


def test_watch_refuses_a_call_that_names_neither_or_both() -> None:
    with pytest.raises(ValidationError, match="watch or precheck"):
        ChangeArgs.model_validate({"schedule_id": ID})
    with pytest.raises(ValidationError, match="not both"):
        ChangeArgs.model_validate({"schedule_id": ID, "watch": ["mail"], "precheck": "price-drop.sh"})
    with pytest.raises(ValidationError, match="file name"):
        ChangeArgs.model_validate({"schedule_id": ID, "precheck": "../price.sh"})


def _record(**changes: object) -> SimpleNamespace:
    """The repeating schedule ``record`` as the store keeps it, with what ``changes`` replaces."""
    fields: dict[str, object] = {
        "id": ID,
        "name": "Price",
        "goal": GOAL,
        "cron": "0 9 * * *",
        "at": None,
        "mode": "task",
        "options": UNSET_OPTIONS.model_copy(update={"watch": (), "precheck": None}),
    }
    fields.update(changes)
    return SimpleNamespace(**fields)


def test_a_watch_call_sets_what_it_names_and_keeps_the_rest() -> None:
    plain: SimpleNamespace = _record()
    sources: ChangeArgs = ChangeArgs.model_validate({"schedule_id": ID, "watch": ["mail"]})
    assert watch_edit(sources, plain) == (("mail",), None)
    checked: SimpleNamespace = _record(options=UNSET_OPTIONS.model_copy(update={"precheck": "old.sh"}))
    cleared: ChangeArgs = ChangeArgs.model_validate({"schedule_id": ID, "precheck": None})
    assert watch_edit(cleared, checked) == ((), None)
    emptied: ChangeArgs = ChangeArgs.model_validate({"schedule_id": ID, "watch": []})
    assert watch_edit(emptied, checked) == ((), "old.sh")


def test_changing_the_check_keeps_the_schedule_beside_it() -> None:
    record: SimpleNamespace = _record()
    plan = edited_plan(record, record.options.watch, "price-drop.sh", False)
    assert (plan.name, plan.goal, plan.cron, plan.mode) == ("Price", GOAL, "0 9 * * *", "task")
    assert (plan.options.precheck, plan.options.watch) == ("price-drop.sh", ())


def test_a_one_time_schedule_takes_no_check() -> None:
    once: SimpleNamespace = _record(cron=None, at="2099-01-01T09:00")
    with pytest.raises(ToolInputError, match="repeating schedule"):
        edited_plan(once, (), "price-drop.sh", False)
    with pytest.raises(ToolInputError, match="repeating schedule"):
        edited_plan(once, ("mail",), None, False)


class _Store:
    """The store a card reads: the one schedule ``record``, by its id."""

    def __init__(self, record: SimpleNamespace) -> None:
        self.record = record

    async def get_schedule(self, schedule_id: str) -> SimpleNamespace:
        assert schedule_id == self.record.id
        return self.record

    async def events_of_kind(self, _run_id: str, _kind: str, _limit: int) -> list[EventRecord]:
        return []


def _ctx(tmp_path: Path, record: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The context a card is prepared in: a checks folder of its own, holding ``CHECK`` as an executable file."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    checks: Path = tmp_path / "checks"
    checks.mkdir(exist_ok=True)
    script: Path = checks / CHECK
    script.write_text("#!/bin/sh\necho '{\"wake\": true}'\n", encoding="utf-8")
    script.chmod(0o700)
    return SimpleNamespace(
        runtime=SimpleNamespace(
            store=_Store(record),
            schedule_zone=ZoneInfo("Europe/Berlin"),
            config=SimpleNamespace(
                scheduler=SimpleNamespace(min_interval_s=300), policy=SimpleNamespace(approvals="ask")
            ),
            approvals=SimpleNamespace(free=False),
        ),
        approvals="ask",
        run_id="run_test",
        workspace=tmp_path,
    )


async def test_the_watch_card_says_what_the_call_sets_or_leaves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked: SimpleNamespace = _record(options=UNSET_OPTIONS.model_copy(update={"precheck": CHECK}))
    watch = _change_tool()
    ctx: SimpleNamespace = _ctx(tmp_path, checked, monkeypatch)
    wake = await watch.prepare({"schedule_id": ID, "precheck": CHECK}, ctx)
    assert wake.action.summary == f'Run "Price" ({ID}) only if its check {CHECK} says to wake'
    cleared = await watch.prepare({"schedule_id": ID, "precheck": None}, ctx)
    assert cleared.action.summary == f'Run "Price" ({ID}) every firing'
    watched = await watch.prepare({"schedule_id": ID, "watch": ["mail"]}, _ctx(tmp_path, _record(), monkeypatch))
    assert watched.action.summary == f'Watch mail before "Price" ({ID}) runs'


async def test_a_watch_call_that_could_not_run_is_refused_before_it_asks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    watch = _change_tool()
    command: SimpleNamespace = _record(
        options=UNSET_OPTIONS.model_copy(
            update={"command": ScheduleCommand(command="./digest.sh", cwd=None, timeout_s=60)}
        )
    )
    cases: tuple[tuple[SimpleNamespace, dict[str, object], str], ...] = (
        (_record(cron=None, at="2099-01-01T09:00"), {"precheck": CHECK}, "repeating schedule"),
        (_record(options=UNSET_OPTIONS.model_copy(update={"precheck": CHECK})), {"watch": ["mail"]}, "not both"),
        (command, {"precheck": CHECK}, "runs no check"),
    )
    for record, arguments, refused in cases:
        with pytest.raises(ToolInputError, match=refused):
            await watch.prepare({"schedule_id": ID, **arguments}, _ctx(tmp_path, record, monkeypatch))


async def test_a_check_that_is_not_there_is_refused_before_the_owner_is_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx: SimpleNamespace = _ctx(tmp_path, _record(), monkeypatch)
    with pytest.raises(PrecheckError, match="not a file"):
        await _create_tool().prepare({"name": "Price", "goal": GOAL, "cron": "0 9 * * *", "precheck": "absent.sh"}, ctx)
    with pytest.raises(PrecheckError, match="not a file"):
        await _change_tool().prepare({"schedule_id": ID, "precheck": "absent.sh"}, ctx)


@pytest.mark.parametrize(
    ("behavior", "glob", "tool", "fits"),
    [
        ("handoff", "schedule_change", "schedule_watch", True),
        ("ask", "schedule_change", "schedule_watch", True),
        ("handoff", "schedule_watch", "schedule_watch", True),
        # Nothing of what a schedule runs first is judged as ``schedule_change``, and a yes there is none here.
        ("handoff", "schedule_watch", "schedule_change", False),
        ("allow", "schedule_change", "schedule_watch", False),
        # Writing what a schedule does (item 4443) is that tool's, and does what making one does.
        ("ask", "schedule_change", "schedule_goal", True),
        ("ask", "schedule_create", "schedule_goal", True),
        ("preapproved", "schedule_change", "schedule_goal", False),
    ],
)
def test_a_stop_at_the_tool_holds_for_what_a_schedule_runs_first(
    behavior: Behavior, glob: str, tool: str, fits: bool
) -> None:
    rule: RuleRecord = RuleRecord(
        id="r",
        position=0,
        enabled=True,
        behavior=behavior,
        tool_glob=glob,
        match_regex="",
        description="",
        created_at=0.0,
    )
    assert rule_fits(rule, tool, 'Watch mail before "Brief" runs') is fits
