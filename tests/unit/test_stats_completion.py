"""``dotx stats completion`` (item 3253): the weekly completion rate, done over started, by provider and schedule."""

import sqlite3
from pathlib import Path

import pytest

from dotagent.cli import build_parser, parse_command
from dotagent.cli_commands import StatsCommand, StatsCompletionCommand
from dotagent.cli_stats import render_completion
from dotagent.store.completion import CompletionReport, StartedRun, completion_report, read_completion

_DAY: float = 86_400.0
_NOW: float = 1_800_000_000.0


def _run(days_ago: float, status: str, model: str = "alpha:one", schedule: str | None = None) -> StartedRun:
    return StartedRun(created_at=_NOW - days_ago * _DAY, status=status, model=model, schedule=schedule)


def test_the_completion_view_is_its_own_command_and_stats_stays_as_it_was() -> None:
    completion = parse_command(build_parser(), ["stats", "completion", "--weeks", "6"])
    assert completion == StatsCompletionCommand(name="stats-completion", weeks=6)
    assert parse_command(build_parser(), ["stats", "completion"]) == StatsCompletionCommand(
        name="stats-completion", weeks=4
    )
    plain = parse_command(build_parser(), ["stats", "--days", "6"])
    assert isinstance(plain, StatsCommand)
    for ignored in (["--by", "model"], ["--run", "run-1"], ["--days", "6"]):
        with pytest.raises(SystemExit):
            parse_command(build_parser(), ["stats", "completion", *ignored])
    with pytest.raises(SystemExit):
        parse_command(build_parser(), ["stats", "--weeks", "6"])


def test_each_week_counts_done_over_started_by_provider_and_schedule() -> None:
    runs: list[StartedRun] = [
        _run(1, "done", schedule="Morning brief"),
        _run(2, "failed", schedule="Morning brief"),
        _run(3, "done", model="beta:two"),
        _run(6.9, "cancelled", model="beta:two", schedule="Nightly tidy"),
        _run(7.1, "done"),
        _run(13.9, "failed", model="beta:two", schedule="Morning brief"),
        _run(14.1, "done"),  # before the two weeks asked for
        _run(-1, "done"),  # after now
    ]
    report: CompletionReport = completion_report(runs, _NOW, weeks=2)
    assert len(report.weeks) == 2
    older, newest = report.weeks
    assert (older.started, older.done, older.rate) == (2, 1, 0.5)
    assert [(slice_.label, slice_.started, slice_.done) for slice_ in older.providers] == [
        ("alpha", 1, 1),
        ("beta", 1, 0),
    ]
    assert [(slice_.label, slice_.started, slice_.done) for slice_ in older.schedules] == [("Morning brief", 1, 0)]
    assert (newest.started, newest.done, newest.rate) == (4, 2, 0.5)
    assert [(slice_.label, slice_.started, slice_.done, slice_.rate) for slice_ in newest.providers] == [
        ("alpha", 2, 1, 0.5),
        ("beta", 2, 1, 0.5),
    ]
    assert [(slice_.label, slice_.started, slice_.done) for slice_ in newest.schedules] == [
        ("Morning brief", 2, 1),
        ("Nightly tidy", 1, 0),
    ]
    assert newest.starts_at == _NOW - 7 * _DAY


def test_a_week_with_no_run_has_no_rate_and_renders_as_such() -> None:
    report: CompletionReport = completion_report([_run(1, "done")], _NOW, weeks=2)
    assert report.weeks[0].started == 0
    assert report.weeks[0].rate is None
    lines: list[str] = render_completion(report)
    assert any("no run started" in line for line in lines)
    assert any("1 of 1 done (100 %)" in line for line in lines)


def test_the_read_counts_schedule_runs_by_name_and_keeps_deleted_chats(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            """
            CREATE TABLE threads (id TEXT PRIMARY KEY, schedule_id TEXT);
            CREATE TABLE schedules (id TEXT PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE runs (id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, model TEXT NOT NULL,
                               status TEXT NOT NULL, created_at REAL NOT NULL, source TEXT NOT NULL);
            CREATE TABLE run_ledger (id TEXT PRIMARY KEY, model TEXT NOT NULL, status TEXT NOT NULL,
                                     created_at REAL NOT NULL, source TEXT NOT NULL, schedule_id TEXT);
            """
        )
        connection.execute("INSERT INTO schedules VALUES ('s1', 'Morning brief')")
        connection.execute("INSERT INTO threads VALUES ('t1', 's1')")
        connection.execute("INSERT INTO threads VALUES ('t2', NULL)")
        connection.execute("INSERT INTO runs VALUES ('r1', 't1', 'alpha:one', 'done', ?, 'schedule')", (_NOW - _DAY,))
        connection.execute("INSERT INTO runs VALUES ('r2', 't2', 'alpha:one', 'failed', ?, 'web')", (_NOW - _DAY,))
        connection.execute(
            "INSERT INTO run_ledger VALUES ('r3', 'beta:two', 'done', ?, 'schedule', 'gone')", (_NOW - 8 * _DAY,)
        )
    report: CompletionReport = read_completion(database, _NOW, weeks=2)
    older, newest = report.weeks
    assert (newest.started, newest.done) == (2, 1)
    assert [(slice_.label, slice_.started, slice_.done) for slice_ in newest.schedules] == [("Morning brief", 1, 1)]
    assert (older.started, older.done) == (1, 1)
    assert [(slice_.label, slice_.started, slice_.done) for slice_ in older.schedules] == [("gone", 1, 1)]
