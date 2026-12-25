"""``dotx stats prompt`` (item 3006): the baseline of the prompt and tool diet, counted from a synthetic store whose
every number is set here, and held to its two promises: the store is only read, and no text of a message is."""

import asyncio
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from dotagent import cli_stats_prompt
from dotagent.cli import build_parser, parse_command
from dotagent.cli_commands import StatsCommand, StatsFailuresCommand, StatsPromptCommand
from dotagent.cli_stats_prompt import cmd_stats_prompt, render_baseline, window_of
from dotagent.core.errors import InvalidValueError, StoreError
from dotagent.store import stats_prompt
from dotagent.store.db import Store
from dotagent.store.stats_prompt import Baseline, Slice, ToolUse, collect_baseline, open_read_only, read_rows

# Text that must never reach the report: a goal, an answer, a message, a tool's result, the arguments of a call.
_CANARY: str = "CANARY-private-words"
_SINCE: float = 1000.0
_UNTIL: float = 2000.0
_SONNET: str = "anthropic:claude-sonnet-5-5"
_PARTS: dict[str, object] = {
    "system": {"Goal": 600, "Trust": 400},
    "tools": {"core": 3200, "browser": 6400},
    "history": {"user": 100},
}
_CORE_ON: dict[str, object] = {"step": 0, "on": ["core"], "off": ["browser"], "turned_on": [], "reason": "grouped"}
_Event = tuple[str, float, str, str]


def _ev(run: str, ts: float, kind: str, **data: object) -> _Event:
    return (run, ts, kind, json.dumps(data))


def _step(run: str, ts: float, model: str, seconds: float, first: float, tokens: tuple[int, int, int]) -> _Event:
    """A step call that ended at ``ts``: its seconds, the first word's, and its input, cached and written tokens."""
    return _ev(run, ts, "model_call", purpose="step", model=model, seconds=seconds, first_token_seconds=first,
               input_tokens=tokens[0], output_tokens=10, cached_tokens=tokens[1], cache_write_tokens=tokens[2],
               error=None)  # fmt: skip


def _calls(run: str, ts: float, tools: tuple[str, ...]) -> list[_Event]:
    return [_ev(run, ts, "tool_call", call_id=str(n), tool=tool, args={}) for n, tool in enumerate(tools)]


def _ui_events(run: str) -> list[_Event]:
    """The run ``ui``: parts, groups with browser turned on at step 3, five tool calls (one with arguments that were not
    JSON, one answered with the refusal of arguments that did not fit), a step and a title call."""
    title: _Event = _ev(run, 1111, "model_call", purpose="chat_title", model=_SONNET, seconds=1.0,
                        first_token_seconds=0.2, input_tokens=100, output_tokens=5, cached_tokens=0,
                        cache_write_tokens=0, error=None)  # fmt: skip
    return [
        _ev(run, 1101, "context_parts", **_PARTS, tools_offered=30, tokens=5000),
        _ev(run, 1102, "tool_groups", **_CORE_ON),
        _ev(run, 1103, "assistant", step=1, text=f"{_CANARY} said", tool_calls=["shell"]),
        _step(run, 1110, _SONNET, 2.0, 0.5, (1000, 800, 50)),
        title,
        *_calls(run, 1112, ("shell", "shell", "shell", "read_file", "browser_snapshot")),
        _ev(run, 1113, "tool_call", call_id="x", tool="shell", args={"__invalid_arguments__": _CANARY}),
        _ev(run, 1115, "tool_result", call_id="3", ok=False, text=f"Invalid arguments for read_file: {_CANARY}"),
        _ev(run, 1117, "tool_result", call_id="4", ok=True, text=f"{_CANARY} page"),
        _ev(run, 1118, "tool_groups", step=3, on=["core", "browser"], off=[], turned_on=["browser"], reason=""),
        _step(run, 1120, _SONNET, 3.0, 0.4, (2000, 1900, 0)),
    ]


def _all_events(made: dict[str, str]) -> list[_Event]:
    chat, sched, review, before = made["chat"], made["sched"], made["review"], made["before"]
    return [
        *_ui_events(made["ui"]),
        _ev(chat, 1201, "context_parts", **_PARTS, tools_offered=20, tokens=4000),
        _ev(chat, 1202, "tool_groups", **_CORE_ON),
        *_calls(chat, 1203, ("shell",)),
        _step(chat, 1215, _SONNET, 3.0, 0.4, (500, 100, 0)),
        *_calls(sched, 1505, ("shell", "shell", "memory")),
        _step(sched, 1510, "claude_code:sonnet", 4.0, 1.0, (500, 450, 0)),
        _ev(review, 1601, "context_parts", **_PARTS, tools_offered=10, tokens=3000),
        *_calls(review, 1602, ("shell",) * 5),
        _step(review, 1610, "opencode_go:deepseek-v4.1-flash", 5.0, 1.5, (1000, 600, 0)),
        *_calls(before, 510, ("browser_act",)),
        _ev(before, 511, "tool_groups", step=2, on=["core"], off=[], turned_on=["email"], reason=""),
    ]


_RUNS: tuple[tuple[str, str, str, str, str, float], ...] = (
    # name, mode, model, source, approvals, created_at
    ("ui", "task", _SONNET, "ui", "yolo", 1100),
    ("chat", "chat", _SONNET, "ui", "ask", 1200),
    ("sched", "task", "claude_code:sonnet", "schedule", "yolo", 1500),
    ("review", "task", "opencode_go:deepseek-v4.1-flash", "review", "auto", 1600),
    ("bare", "chat", _SONNET, "ui", "ask", 1700),
    ("before", "task", _SONNET, "ui", "ask", 500),
)


async def _create(path: Path) -> dict[str, str]:
    """The tables and runs of the store, made by its own code, each run with canary text for its goal and answer."""
    store: Store = await Store.open(path, path.parent / "screenshots")
    thread = await store.create_thread(f"{_CANARY} title", "test")
    made: dict[str, str] = {"thread": thread.id}
    for name, mode, model, source, approvals, _ in _RUNS:
        run = await store.create_run(
            thread.id, f"{_CANARY} goal", mode, model, None, source, "medium", "standard", None, approvals, False,
            None, None,
        )  # fmt: skip
        made[name] = run.id
        await store.finish_run(run.id, "done", f"{_CANARY} answer")
    await store.close()
    return made


def synthetic_store(path: Path) -> None:
    """A store with real tables and the runs of :data:`_RUNS`: ``ui`` a task on the direct API in yolo with one
    "wrong" reaction; ``chat`` a chat in ask mode whose "wrong" was taken back; ``sched`` a schedule's task on the
    Claude plan (no parts, no groups); ``review`` a review on another provider; ``bare`` a run that recorded nothing
    and ``before`` one created before the window. A message, a title and every text of an event carry the canary."""
    made: dict[str, str] = asyncio.run(_create(path))
    with closing(sqlite3.connect(path)) as connection:
        for name, *_, created in _RUNS:
            connection.execute("UPDATE runs SET created_at = ? WHERE id = ?", (created, made[name]))
        connection.executemany("INSERT INTO events (run_id, ts, kind, data) VALUES (?, ?, ?, ?)", _all_events(made))
        connection.execute("INSERT INTO messages (thread_id, seq, body) VALUES (?, 1, ?)", (made["thread"], _CANARY))
        connection.executemany(
            "INSERT INTO reactions (run_id, message, reaction, thread_id, created_at, removed_at)"
            " VALUES (?, 'm', 'wrong', ?, 1, ?)",
            [(made["ui"], made["thread"], None), (made["chat"], made["thread"], 2)],
        )
        connection.commit()


@pytest.fixture
def store(tmp_path: Path) -> Path:
    synthetic_store(tmp_path / "dot.sqlite3")
    return tmp_path / "dot.sqlite3"


@pytest.fixture
def baseline(store: Path) -> Baseline:
    return collect_baseline(store, _SINCE, _UNTIL)


def _by_key(slices: tuple[Slice, ...]) -> dict[str, Slice]:
    return {entry.key: entry for entry in slices}


def _runs_of(baseline: Baseline, dimension: str) -> dict[str, int]:
    return {key: entry.runs for key, entry in _by_key(baseline.cuts[dimension]).items()}


def _tools(baseline: Baseline, scope: str) -> ToolUse:
    return next(use for use in baseline.tools if use.scope == scope)


def test_every_source_and_run_is_counted_and_a_run_before_the_window_is_not(baseline: Baseline) -> None:
    assert baseline.total.runs == 5
    assert _runs_of(baseline, "source") == {"ui": 3, "schedule": 1, "review": 1}
    assert _runs_of(baseline, "harness") == {"dot": 4, "claude_code": 1}
    assert _runs_of(baseline, "provider") == {"anthropic": 3, "claude_code": 1, "opencode_go": 1}
    assert _runs_of(baseline, "mode") == {"task": 3, "chat": 2}
    assert _runs_of(baseline, "approvals") == {"ask": 2, "yolo": 2, "auto": 1}
    assert (baseline.window.since, baseline.window.until) == ("1970-01-01T00:16:40Z", "1970-01-01T00:33:20Z")


def test_the_first_step_is_read_as_sizes_over_the_runs_that_recorded_it(baseline: Baseline) -> None:
    context = baseline.total.context
    assert context.snapshots == 3
    assert (context.system_chars.median, context.system_chars.mean) == (1000, 1000)
    assert context.tools_chars.median == 9600
    assert context.tools_tokens.median == 3000
    assert context.tools_offered.median == 20
    assert context.request_tokens.median == 4000
    schedule = _by_key(baseline.cuts["source"])["schedule"]
    assert schedule.context.snapshots == 0
    assert schedule.context.system_chars.median is None


def test_tools_are_counted_by_runs_not_calls_and_reviews_are_left_out(baseline: Baseline) -> None:
    everything: ToolUse = _tools(baseline, "all")
    assert everything.runs == 4
    shell = next(tool for tool in everything.tools if tool.tool == "shell")
    assert (shell.runs, shell.calls, shell.share, shell.group) == (3, 7, 0.75, "core")
    assert everything.tools[0].tool == "shell"
    snapshot = next(tool for tool in everything.tools if tool.tool == "browser_snapshot")
    assert (snapshot.runs, snapshot.group) == (1, "browser")
    assert {use.scope for use in baseline.tools} == {"all", "mode:chat", "mode:task", "source:schedule", "source:ui"}
    assert _tools(baseline, "mode:chat").runs == 2
    assert [tool.tool for tool in _tools(baseline, "source:schedule").tools] == ["memory", "shell"]


def test_a_group_turned_on_while_a_run_worked_is_counted_by_group_and_source(baseline: Baseline) -> None:
    turn_ons = baseline.total.turn_ons
    assert (turn_ons.runs_recorded, turn_ons.runs_with_turn_on, turn_ons.turn_ons) == (2, 1, 1)
    assert turn_ons.share == 0.5
    assert [(entry.source, entry.group, entry.runs, entry.turn_ons) for entry in baseline.turn_ons_by_source] == [
        ("ui", "browser", 1, 1)
    ]
    groups = {use.group: use for use in baseline.groups}
    assert (groups["browser"].turned_on_runs, groups["browser"].used_runs, groups["browser"].started_on) == (1, 1, 0)
    assert groups["core"].started_on == 2
    # The Claude plan's run recorded no groups: it is not in the rate, not counted as a run with none turned on.
    assert _by_key(baseline.cuts["harness"])["claude_code"].turn_ons.runs_recorded == 0
    assert "email" not in groups


def test_the_cache_is_split_by_provider_and_harness_and_not_pooled(baseline: Baseline) -> None:
    steps = {(cell.provider, cell.harness): cell for cell in baseline.cache_cells}
    assert set(steps) == {("anthropic", "dot"), ("claude_code", "claude_code"), ("opencode_go", "dot")}
    direct = steps[("anthropic", "dot")]
    assert (direct.calls, direct.input_tokens, direct.cached_tokens, direct.cache_write_tokens) == (3, 3500, 2800, 50)
    assert direct.share == 0.8
    assert steps[("claude_code", "claude_code")].share == 0.9
    assert steps[("opencode_go", "dot")].share == 0.6
    # Every purpose's calls: the title call adds its input to the direct API's cell.
    every = {(cell.provider, cell.harness): cell for cell in baseline.cache_cells_all_calls}
    assert (every[("anthropic", "dot")].calls, every[("anthropic", "dot")].input_tokens) == (4, 3600)
    assert _by_key(baseline.cuts["harness"])["claude_code"].cache.share == 0.9
    assert baseline.total.cache.input_tokens == 5000
    assert baseline.total.cache.cached_tokens == 3850


def test_the_start_and_the_first_word_are_counted_from_the_runs_creation(baseline: Baseline) -> None:
    timing = baseline.total.timing
    # ui: asked at 1110 - 2 = 1108, 8 s after its creation at 1100, its first word 0.5 s on; chat: 12 and 12.4;
    # schedule: 6 and 7; review: 1610 - 5 - 1600 = 5 and 6.5. A run that made no step call is not timed.
    assert timing.first_call_s.n == 4
    assert timing.first_call_s.median == 7.0
    assert timing.first_call_s.p90 == 12.0
    assert (timing.first_word_s.n, timing.first_word_s.median) == (4, 7.75)


def test_arguments_that_did_not_hold_up_are_a_rate_over_the_tool_calls(baseline: Baseline) -> None:
    arguments = baseline.total.arguments
    assert (arguments.tool_calls, arguments.invalid_json, arguments.rejected) == (15, 1, 1)
    assert arguments.rate == round(2 / 15, 5)


def test_a_wrong_reaction_still_standing_is_counted_per_hundred_runs(baseline: Baseline) -> None:
    assert (baseline.total.wrong.runs, baseline.total.wrong.per_100_runs) == (1, 20.0)
    assert _by_key(baseline.cuts["source"])["ui"].wrong.per_100_runs == pytest.approx(33.33)


def test_no_text_of_any_message_reaches_the_report(baseline: Baseline) -> None:
    assert _CANARY not in baseline.model_dump_json()
    assert _CANARY not in "\n".join(render_baseline(baseline))


def test_the_connection_refuses_to_read_a_message_a_goal_or_an_answer_and_to_write(store: Path) -> None:
    with closing(open_read_only(store)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 6
        assert connection.execute("SELECT id, source, mode, approvals, model FROM runs").fetchall()
        for forbidden in (
            "SELECT goal FROM runs",
            "SELECT result FROM runs",
            "SELECT * FROM runs",
            "SELECT body FROM messages",
            "SELECT title FROM threads",
            "SELECT content FROM memories",
            "SELECT json_extract(body, '$') FROM messages",
        ):
            with pytest.raises(sqlite3.DatabaseError, match=r"prohibited|not authorized"):
                connection.execute(forbidden).fetchall()
        for write in (
            "UPDATE runs SET source = 'x'",
            "DELETE FROM events",
            "CREATE TABLE stolen (x)",
            "PRAGMA journal_mode = off",
        ):
            with pytest.raises(sqlite3.DatabaseError):
                connection.execute(write)  # fmt: skip


def test_a_query_that_reached_for_text_fails_the_report_and_does_not_return_it(
    store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reaching: str = "SELECT r.id, r.goal, r.mode, r.approvals, r.model, r.status, r.created_at FROM runs AS r"
    monkeypatch.setattr(stats_prompt, "_RUNS_SQL", reaching)
    with pytest.raises(StoreError, match="could not be read"):
        read_rows(store, _SINCE, _UNTIL)


def test_the_store_is_left_as_it_was(store: Path) -> None:
    before: str = hashlib.sha256(store.read_bytes()).hexdigest()
    files: set[str] = {entry.name for entry in store.parent.iterdir()}
    stat = store.stat()
    collect_baseline(store, _SINCE, _UNTIL)
    assert hashlib.sha256(store.read_bytes()).hexdigest() == before
    assert (store.stat().st_size, store.stat().st_mtime_ns) == (stat.st_size, stat.st_mtime_ns)
    # A reader of a WAL database makes the index of its log (``-shm``) when none is there; it adds nothing else.
    assert {entry.name for entry in store.parent.iterdir()} - files <= {"dot.sqlite3-shm", "dot.sqlite3-wal"}


def test_a_store_with_no_runs_gives_an_empty_report(tmp_path: Path) -> None:
    async def make() -> None:
        await (await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")).close()

    asyncio.run(make())
    empty: Baseline = collect_baseline(tmp_path / "dot.sqlite3", _SINCE, _UNTIL)
    assert empty.total.runs == 0
    assert empty.cache_cells == ()
    assert "No runs in that window." in render_baseline(empty)


def test_the_command_prints_the_tables_and_writes_the_json_it_reads_back(
    tmp_path: Path, store: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli_stats_prompt, "db_path", lambda: store)
    target: Path = tmp_path / "baseline.json"
    command = parse_command(
        build_parser(), ["stats", "prompt", "--since", "1970-01-01", "--until", "2100-01-01", "--json", str(target)]
    )
    assert isinstance(command, StatsPromptCommand)
    assert asyncio.run(cmd_stats_prompt(command)) == 0
    shown: str = capsys.readouterr().out
    assert "By source" in shown
    assert "Tools by runs, not calls: all (5 runs;" in shown
    assert "anthropic / dot" in shown
    written: str = target.read_text(encoding="utf-8")
    assert Baseline.model_validate_json(written).total.runs == 6
    assert _CANARY not in written
    assert json.loads(written)["schema_version"] == stats_prompt.SCHEMA_VERSION


def test_the_json_is_never_written_over_the_store(store: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_stats_prompt, "db_path", lambda: store)
    command = StatsPromptCommand(
        name="stats-prompt", since=date(1970, 1, 1), until=date(2100, 1, 1), json_path=str(store)
    )
    with pytest.raises(InvalidValueError, match="not written over the store"):
        asyncio.run(cmd_stats_prompt(command))
    with closing(sqlite3.connect(store)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 6


def test_the_window_is_the_last_days_or_two_utc_dates() -> None:
    now: float = 1_000_000.0
    assert window_of(StatsPromptCommand(name="stats-prompt"), now) == (now - 30 * 86400, now)
    assert window_of(StatsPromptCommand(name="stats-prompt", days=2), now) == (now - 2 * 86400, now)
    dated = StatsPromptCommand(name="stats-prompt", since=date(2026, 11, 29), until=date(2026, 12, 9))
    assert window_of(dated, now) == (1_795_910_400.0, 1_796_774_400.0)
    assert window_of(StatsPromptCommand(name="stats-prompt", until=date(1970, 1, 3)), now) == (0.0, 172_800.0)
    empty = StatsPromptCommand(name="stats-prompt", since=date(2026, 12, 9), until=date(2026, 12, 9))
    with pytest.raises(InvalidValueError, match="ends before it begins"):
        window_of(empty, now)


def test_the_prompt_view_is_its_own_command_and_the_other_views_stay_as_they_were() -> None:
    parsed = parse_command(
        build_parser(), ["stats", "prompt", "--since", "2026-11-29", "--until", "2026-12-09", "--json", "out.json"]
    )
    assert parsed == StatsPromptCommand(
        name="stats-prompt", since=date(2026, 11, 29), until=date(2026, 12, 9), json_path="out.json"
    )
    assert parse_command(build_parser(), ["stats", "prompt", "--days", "9"]) == StatsPromptCommand(
        name="stats-prompt", days=9
    )
    assert parse_command(build_parser(), ["stats", "failures"]) == StatsFailuresCommand(name="stats-failures", days=30)
    plain = parse_command(build_parser(), ["stats"])
    assert isinstance(plain, StatsCommand)
    assert plain.days == 30
    for refused in (
        ["stats", "prompt", "--by", "model"],
        ["stats", "prompt", "--run", "run-1"],
        ["stats", "prompt", "--days", "3", "--since", "2026-11-29"],
        ["stats", "--since", "2026-11-29"],
        ["stats", "failures", "--json", "out.json"],
        ["stats", "prompt", "--since", "yesterday"],
    ):
        with pytest.raises(SystemExit):
            parse_command(build_parser(), refused)
