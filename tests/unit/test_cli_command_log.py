"""The CLI logs a command's result without its arguments (item 2620), and ``dotx stats`` counts those lines."""

import json
from collections import Counter
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import structlog
from structlog.testing import capture_logs
from structlog.typing import EventDict

from dotagent import cli
from dotagent.cli_commands import Command, StatsCommand
from dotagent.cli_stats import cmd_stats, read_cli_command_counts, render_cli_command_counts
from dotagent.core.errors import DotError

type Dispatch = Callable[[Command], Coroutine[None, None, int]]


def _prepare_cli(monkeypatch: pytest.MonkeyPatch, argv: list[str], dispatch: Dispatch) -> None:
    monkeypatch.setattr(cli.sys, "argv", argv)
    monkeypatch.setattr(cli, "ensure_layout", lambda: None)
    monkeypatch.setattr("dotagent.core.logs.configure_logging", lambda *_: None)
    monkeypatch.setattr(cli, "dispatch", dispatch)


def _command_lines(logs: list[EventDict]) -> list[EventDict]:
    return [entry for entry in logs if entry["event"] == "cli_command_ran"]


def test_a_successful_command_logs_its_name_and_result_but_not_its_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def dispatch(_command: Command) -> int:
        return 7

    _prepare_cli(monkeypatch, ["dotx", "run", "a private goal"], dispatch)
    with capture_logs() as logs, pytest.raises(SystemExit) as stopped:
        cli.main()

    assert stopped.value.code == 7
    [line] = _command_lines(logs)
    assert line["command"] == "run"
    assert line["exit_code"] == 7
    assert line["seconds"] >= 0
    assert line["error"] is None
    assert "a private goal" not in str(line)


def test_a_raised_command_logs_the_exception_class_without_its_message(monkeypatch: pytest.MonkeyPatch) -> None:
    async def dispatch(_command: Command) -> int:
        raise RuntimeError("private path or goal")

    _prepare_cli(monkeypatch, ["dotx", "run", "a private goal"], dispatch)
    with capture_logs() as logs, pytest.raises(RuntimeError, match="private path or goal"):
        cli.main()

    [line] = _command_lines(logs)
    assert line["command"] == "run"
    assert line["exit_code"] == 1
    assert line["error"] == "RuntimeError"
    assert "private" not in str(line)


def test_a_command_that_exits_logs_the_status_it_exits_with(monkeypatch: pytest.MonkeyPatch) -> None:
    async def dispatch(_command: Command) -> int:
        raise SystemExit(3)

    _prepare_cli(monkeypatch, ["dotx", "run", "a private goal"], dispatch)
    with capture_logs() as logs, pytest.raises(SystemExit) as stopped:
        cli.main()

    assert stopped.value.code == 3
    [line] = _command_lines(logs)
    assert line["exit_code"] == 3
    assert line["error"] == "SystemExit"


def test_a_successful_system_exit_logs_no_error_class(monkeypatch: pytest.MonkeyPatch) -> None:
    async def dispatch(_command: Command) -> int:
        raise SystemExit(0)

    _prepare_cli(monkeypatch, ["dotx", "run", "a goal"], dispatch)
    with capture_logs() as logs, pytest.raises(SystemExit) as stopped:
        cli.main()

    assert stopped.value.code == 0
    [line] = _command_lines(logs)
    assert line["exit_code"] == 0
    assert line["error"] is None


def test_a_handled_dot_error_logs_its_class_with_the_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    async def dispatch(_command: Command) -> int:
        raise DotError("private path or goal", {})

    _prepare_cli(monkeypatch, ["dotx", "run", "a private goal"], dispatch)
    with capture_logs() as logs, pytest.raises(SystemExit) as stopped:
        cli.main()

    assert stopped.value.code == 2
    [line] = _command_lines(logs)
    assert line["command"] == "run"
    assert line["exit_code"] == 2
    assert line["error"] == "DotError"
    assert "private" not in str(line)


def test_the_daemon_command_is_not_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    async def dispatch(_command: Command) -> int:
        return 0

    _prepare_cli(monkeypatch, ["dotx", "daemon"], dispatch)
    monkeypatch.setattr(cli, "ensure_space_efficient_heap", lambda: None)
    with capture_logs() as logs, pytest.raises(SystemExit):
        cli.main()

    assert not _command_lines(logs)


def test_command_counts_read_both_log_files_and_ignore_invalid_or_out_of_window_lines(tmp_path: Path) -> None:
    log_file: Path = tmp_path / "dotx.log"
    start: datetime = datetime(2026, 12, 1, tzinfo=UTC)
    end: datetime = start + timedelta(days=3)

    def line(at: datetime, command: str, event: str) -> str:
        return json.dumps({"timestamp": at.isoformat(), "event": event, "command": command, "level": "info"})

    (tmp_path / "dotx.log.1").write_text(
        "\n".join(
            [
                line(start - timedelta(seconds=1), "old", "cli_command_ran"),
                line(start, "run", "cli_command_ran"),
                "not json",
                json.dumps({"timestamp": "not a timestamp", "event": "cli_command_ran", "command": "bad"}),
                '{"timestamp": "2026-12-02T00:00:00", "event": "cli_command_ran", "comm',
            ]
        ),
        encoding="utf-8",
    )
    log_file.write_text(
        "\n".join(
            [
                line(start + timedelta(days=1), "run", "cli_command_ran"),
                line(start + timedelta(days=2), "stats", "cli_command_ran"),
                line(end, "future", "cli_command_ran"),
                line(start, "not-a-command", "other_event"),
            ]
        ),
        encoding="utf-8",
    )

    counts: Counter[str] = read_cli_command_counts(log_file, start.timestamp(), end.timestamp())
    assert counts == Counter({"run": 2, "stats": 1})
    assert render_cli_command_counts(counts, 3) == [
        "",
        "Commands run in the last 3 days:",
        "      2  run",
        "      1  stats",
    ]


def test_command_counts_read_the_timestamp_the_log_writes(tmp_path: Path) -> None:
    """``configure_logging`` stamps a line in local time with no offset; the window is read in the same time."""
    stamp: EventDict = structlog.processors.TimeStamper(fmt="iso", utc=False)(None, "info", {})
    log_file: Path = tmp_path / "dotx.log"
    log_file.write_text(
        json.dumps({"timestamp": stamp["timestamp"], "event": "cli_command_ran", "command": "doctor"}) + "\n",
        encoding="utf-8",
    )
    now: float = datetime.now().timestamp()

    assert read_cli_command_counts(log_file, now - 60, now + 60) == Counter({"doctor": 1})
    assert read_cli_command_counts(log_file, now + 60, now + 120) == Counter()


def test_command_counts_without_a_log_are_none(tmp_path: Path) -> None:
    assert read_cli_command_counts(tmp_path / "dotx.log", 0, 1) == Counter()
    assert render_cli_command_counts(Counter(), 30) == ["", "Commands run in the last 30 days:", "  none"]


async def test_stats_includes_command_counts_in_its_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("dotagent.cli_stats.collect_statistics", lambda *_: None)
    monkeypatch.setattr("dotagent.cli_stats.render_stats", lambda *_: ["Existing stats"])
    monkeypatch.setattr("dotagent.cli_stats.read_cli_command_counts", lambda *_: Counter({"run": 2}))

    code: int = await cmd_stats(StatsCommand(name="stats", days=3, by="tool", run=None))

    assert code == 0
    assert capsys.readouterr().out.splitlines() == [
        "Existing stats",
        "",
        "Commands run in the last 3 days:",
        "      2  run",
    ]
