"""``dotx stats failures`` (item 2612): the endings of runs counted from what Dot wrote under its own marks."""

from pathlib import Path

import pytest

from dotagent.agent.verify import OpenAct, unverified_result
from dotagent.cli import build_parser, parse_command
from dotagent.cli_commands import StatsCommand, StatsFailuresCommand
from dotagent.store.db import Store
from dotagent.store.endings import GOAL_CHECK_MARK, GOAL_CHECK_UNAVAILABLE, UNVERIFIED_MARK
from dotagent.store.failures import (
    NO_TOOL,
    UNNAMED_ACTS,
    Count,
    RunEnd,
    check_note_of,
    failure_report,
    open_acts_of,
    read_run_ends,
    run_end_of,
)
from dotagent.store.models import RunRecord


def test_the_failures_view_is_its_own_command_and_stats_stays_as_it_was() -> None:
    failures = parse_command(build_parser(), ["stats", "failures", "--days", "6"])
    assert failures == StatsFailuresCommand(name="stats-failures", days=6)
    plain = parse_command(build_parser(), ["stats", "--days", "6"])
    assert isinstance(plain, StatsCommand)
    assert plain.by == "all"
    for ignored in (["--by", "model"], ["--run", "run-1"]):
        with pytest.raises(SystemExit):
            parse_command(build_parser(), ["stats", "failures", *ignored])


def test_a_cut_list_of_open_acts_counts_the_acts_it_did_not_name_and_the_last_mark_wins() -> None:
    acts: list[OpenAct] = [OpenAct(kind="file", target=f"/tmp/{index}.md", tool="write_file") for index in range(14)]
    result: str = unverified_result("Done.", acts, UNVERIFIED_MARK)
    found: tuple[str, ...] = open_acts_of(result)
    assert len(found) == 14
    assert found.count(UNNAMED_ACTS) == 2
    assert check_note_of(f"A.{GOAL_CHECK_MARK}the evidence is not sufficient.{GOAL_CHECK_MARK}handed back. Why") == (
        "handed back"
    )


@pytest.mark.parametrize(
    ("note", "kind"),
    [
        ("the goal is still not reached after 4 rounds of further work. The report says", "the goal is still not "
         "reached after N"),
        (f"{GOAL_CHECK_UNAVAILABLE}: the Claude plan's limit", GOAL_CHECK_UNAVAILABLE),
        ("The report's Verification table: entries never checked", "the report's verification table"),
    ],
)  # fmt: skip
def test_the_goal_checks_note_is_counted_by_its_first_words(note: str, kind: str) -> None:
    assert check_note_of(f"The answer.{GOAL_CHECK_MARK}{note}") == kind
    assert check_note_of("The answer, no check note.") == ""


def _end(source: str, status: str, result: str, last_tool: str | None) -> RunEnd:
    return run_end_of(("run", source, "claude_code:sonnet", status, result, None, last_tool))


def test_the_report_counts_endings_by_source_and_the_last_tool_of_failed_runs() -> None:
    unverified: str = unverified_result(
        "Done.", [OpenAct(kind="file", target="/tmp/a.md", tool="write_file")], UNVERIFIED_MARK
    )
    report = failure_report(
        [
            _end("ui", "done", "All set.", "finish"),
            _end("ui", "failed", unverified, "finish"),
            _end("ui", "cancelled", "The run was stopped.", "shell"),
            _end("team", "done", "Part done.", "finish"),
        ]
    )
    assert (report.runs, report.done, report.failed, report.cancelled) == (4, 2, 1, 1)
    ui = report.sources[0]
    assert (ui.source, ui.runs, ui.done) == ("ui", 3, 1)
    assert set(ui.endings) == {Count(label="unverified", runs=1), Count(label="stopped", runs=1)}
    assert report.last_tools == (Count(label="finish", runs=1),)
    assert report.open_acts == (Count(label="write_file: file written, not read back since", runs=1),)


async def test_the_runs_are_read_from_a_real_store_with_their_source_and_last_tool(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    thread = await store.create_thread("t", "test")
    parent: RunRecord = await store.create_run(
        thread.id,
        "goal",
        "task",
        "claude_code:sonnet",
        None,
        "ui",
        "medium",
        "standard",
        None,
        "ask",
        False,
        None,
        None,
    )
    await store.add_event(parent.id, "tool_call", {"call_id": "a", "tool": "shell", "args": {}})
    await store.add_event(parent.id, "tool_call", {"call_id": "b", "tool": "finish", "args": {}})
    await store.finish_run(parent.id, "failed", "It broke.")
    helper: RunRecord = await store.create_run(
        thread.id, "part", "task", "claude_code:opus", parent.id, "delegate", "medium", "standard", None, "ask", False,
        None, None,
    )  # fmt: skip
    await store.finish_run(helper.id, "done", "Part done.")
    working: RunRecord = await store.create_run(
        thread.id, "later", "task", "claude_code:sonnet", None, "ui", "medium", "standard", None, "ask", False, None,
        None,
    )  # fmt: skip
    await store.close()
    ends = {end.run_id: end for end in read_run_ends(tmp_path / "dot.sqlite3", 0.0)}
    assert working.id not in ends
    assert (ends[parent.id].source, ends[parent.id].last_tool) == ("ui", "finish")
    assert (ends[helper.id].source, ends[helper.id].last_tool) == ("delegate", NO_TOOL)
