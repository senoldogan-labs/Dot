"""The statistics of the runs that happened: counted from a real database file that holds real runs and events."""

import sqlite3
import time
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.cli_stats import (
    render_learning,
    render_model,
    render_run_costs,
    render_stats,
    render_tool_health,
)
from dotagent.core.errors import StoreError
from dotagent.core.types import JsonObject
from dotagent.llm.calls import CALL_EVENT
from dotagent.llm.types import INVALID_ARGUMENTS_KEY
from dotagent.store.db import Store
from dotagent.store.endings import GOAL_CHECK_MARK, GOAL_CHECK_UNAVAILABLE, RESULT_STALLED, RESULT_STOPPED
from dotagent.store.models import MemoryScore, RunRecord, RunStatus
from dotagent.store.stats import (
    ACT_TOOLS,
    ActStats,
    DayOutcomes,
    LearningStats,
    ModelStats,
    NoteScore,
    PlaybookComparison,
    RunCosts,
    RunStatistics,
    SiteOutcomes,
    TimeStats,
    ToolStats,
    WebFailures,
    collect_run_costs,
    collect_statistics,
    day_outcomes,
    failure_cause,
    nearest_rank,
    site_outcomes,
)

DAY_S: float = 86400.0
NO_LEARNING: LearningStats = LearningStats(
    runs_handed_notes=0,
    notes=(),
    runs_reading_playbooks=0,
    comparisons=(),
)


async def _run(
    store: Store, thread_id: str, model: str, status: RunStatus, result: str, steps: int, tokens: int
) -> RunRecord:
    run: RunRecord = await store.create_run(
        thread_id, "goal", "task", model, None, "test", "medium", "standard", None, "ask", False, None, None
    )
    await store.set_run_steps(run.id, steps)
    await store.add_run_tokens(run.id, tokens, tokens // 10)
    await store.finish_run(run.id, status, result)
    return run


async def _events(store: Store, run_id: str, events: list[tuple[str, JsonObject]]) -> None:
    for kind, data in events:
        await store.add_event(run_id, kind, data)


def _call(args: JsonObject) -> tuple[str, JsonObject]:
    return "tool_call", {"call_id": "c", "tool": "shell", "args": args}


def _result(ok: bool) -> tuple[str, JsonObject]:
    """A shell result as it was recorded before the wait at the gate was measured."""
    return "tool_result", {"call_id": "c", "tool": "shell", "ok": ok, "text": "", "images": [], "seconds": 0.0}


def _timed_result(tool: str, ok: bool, seconds: float, waited_s: float) -> tuple[str, JsonObject]:
    return "tool_result", {
        "call_id": "c",
        "tool": tool,
        "ok": ok,
        "text": "",
        "images": [],
        "seconds": seconds,
        "waited_s": waited_s,
    }


def _failed_result(tool: str, text: str, seconds: float) -> tuple[str, JsonObject]:
    """A failed result with the text that says why."""
    return "tool_result", {
        "call_id": "c",
        "tool": tool,
        "ok": False,
        "text": text,
        "images": [],
        "seconds": seconds,
        "waited_s": 0.0,
    }


def _act_result(tool: str, site: str, steps: int, ok: bool, seconds: float) -> tuple[str, JsonObject]:
    """An act result as it is recorded since the steps of a batch and the site were counted."""
    return "tool_result", {
        "call_id": "c",
        "tool": tool,
        "ok": ok,
        "text": "",
        "images": [],
        "seconds": seconds,
        "waited_s": 0.0,
        "site": site,
        "steps": steps,
    }


def _model_call(purpose: str, seconds: float, cached_tokens: int) -> tuple[str, JsonObject]:
    return CALL_EVENT, {
        "purpose": purpose,
        "model": "ollama:a",
        "seconds": seconds,
        "input_tokens": 100,
        "output_tokens": 1,
        "cached_tokens": cached_tokens,
        "error": None,
    }


def _cut_step(seconds: float) -> tuple[str, JsonObject]:
    """A step whose call a stop cut off: no reply, no tokens."""
    return CALL_EVENT, {
        "purpose": "step",
        "model": "ollama:a",
        "seconds": seconds,
        "input_tokens": 0,
        "output_tokens": 0,
        "cached_tokens": 0,
        "error": "cancelled",
    }


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[Path]:
    path: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(path, tmp_path / "screenshots")
    thread = await store.create_thread("t", "test")
    finished: RunRecord = await _run(store, thread.id, "ollama:a", "done", "answer", 3, 3000)
    await _events(
        store,
        finished.id,
        [
            _call({"command": "ls"}),
            _call({INVALID_ARGUMENTS_KEY: "{"}),
            _call({"command": "pwd"}),
            _result(True),
            _result(False),
            _result(True),
            ("stall", {"warnings": 1}),
            ("compacted", {"compaction": 1}),
            # Recorded before a step's seconds were: it is left out of the slowdown curve.
            ("assistant", {"step": 1}),
            ("assistant", {"step": 2, "seconds": 1.5}),
            ("assistant", {"step": 7, "seconds": 4.0}),
            # The newest step recorded the input tokens it sent as well; the older ones did not.
            ("assistant", {"step": 12, "seconds": 9.0, "input_tokens": 12000}),
            _model_call("step", 1.0, 100),
            _model_call("step", 3.0, 0),
            _model_call("step", 2.0, 0),
            _model_call("step", 10.0, 50),
            _cut_step(300.0),
            _model_call("compaction", 4.0, 0),
            _model_call("goal_check", 0.5, 0),
            *[_call({"step": number}) for number in range(4)],
            _timed_result("browser_act", True, 2.0, 0.0),
            _timed_result("browser_act", False, 6.0, 1.5),
            _timed_result("browser_act", True, 1.0, 0.0),
            _timed_result("read_file", True, 0.25, 0.0),
            # The three acts above were recorded before their steps were counted; these three were not.
            _act_result("browser_act", "x.com", 1, True, 2.0),
            _act_result("browser_act", "x.com", 4, True, 3.0),
            _act_result("desktop_act", "Safari", 1, False, 1.0),
            # The web failures by cause, the calls refused for their arguments, and a delegated run.
            *[_call({"url": f"https://x.test/{number}"}) for number in range(8)],
            _failed_result("web_fetch", "web_fetch got HTTP 404 from https://x.test/careers/. <web_content>", 0.1),
            _failed_result("web_fetch", "the host name could not be resolved | context={}", 0.1),
            _failed_result("web_search", "DuckDuckGo is limiting the searches of this machine (its bot check).", 0.1),
            _failed_result("web_fetch", "web_fetch got HTTP 403 from https://x.test/search. <web_content>", 0.1),
            _failed_result("web_fetch", "the request failed in transit | context={}", 0.1),
            _failed_result("web_search", "Invalid arguments for web_search: max_results: Input should be <= 10.", 0.1),
            _failed_result("shell", "Invalid arguments for shell: command: Field required.", 0.1),
            _timed_result("delegate", True, 30.0, 0.0),
        ],
    )
    # Made before the calls were timed: it recorded no model call.
    await _run(store, thread.id, "ollama:a", "cancelled", RESULT_STOPPED, 1, 1000)
    stalled: RunRecord = await _run(store, thread.id, "ollama:b", "failed", RESULT_STALLED, 4, 4000)
    await _events(
        store,
        stalled.id,
        [
            _call({"command": "false"}),
            _result(False),
            _model_call("step", 7.0, 0),
            _call({"command": "sleep 1"}),
            _timed_result("shell", False, 9.0, 8.0),
        ],
    )
    old: RunRecord = await _run(store, thread.id, "ollama:a", "done", "long ago", 50, 50000)
    await store.close()
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE runs SET created_at = ? WHERE id = ?", (time.time() - 90 * DAY_S, old.id))
    yield path


def _by_model(stats: RunStatistics) -> dict[str, ModelStats]:
    return {entry.model: entry for entry in stats.models}


def test_the_runs_and_their_events_are_counted_per_model(database: Path) -> None:
    stats: RunStatistics = collect_statistics(database, time.time() - 30 * DAY_S)
    assert [entry.model for entry in stats.models] == ["ollama:a", "ollama:b"]
    first: ModelStats = _by_model(stats)["ollama:a"]
    assert first.runs == 2
    assert [(count.ending, count.runs) for count in first.endings] == [("finished", 1), ("stopped", 1)]
    assert (first.steps, first.input_tokens, first.output_tokens) == (4, 4000, 400)
    assert (first.tool_calls, first.tool_errors, first.invalid_arguments) == (15, 10, 1)
    # Two calls were refused for arguments that did not fit, whatever the tool.
    assert first.rejected_arguments == 2
    assert (first.stalls, first.compaction.compactions) == (1, 1)
    # One compaction over the four steps of the model's runs, 4 of the 320.5 model seconds.
    assert first.compaction.per_100_steps == 25.0
    assert first.compaction.share == pytest.approx(4.0 / 320.5)
    assert first.web == WebFailures(not_found=2, throttled=1, blocked=1, transit=1, other=0)
    assert (first.delegation.runs, first.delegation.seconds) == (1, 30.0)
    second: ModelStats = _by_model(stats)["ollama:b"]
    assert [(count.ending, count.runs) for count in second.endings] == [("stalled", 1)]
    assert (second.tool_calls, second.tool_errors, second.invalid_arguments) == (2, 2, 0)
    assert second.web == WebFailures(not_found=0, throttled=0, blocked=0, transit=0, other=0)
    assert second.compaction.per_100_steps == 0.0


def test_a_longer_window_takes_in_the_older_runs(database: Path) -> None:
    stats: RunStatistics = collect_statistics(database, time.time() - 365 * DAY_S)
    assert _by_model(stats)["ollama:a"].runs == 3


def test_the_time_of_a_model_comes_from_the_calls_its_timed_runs_recorded(database: Path) -> None:
    stats: RunStatistics = collect_statistics(database, time.time() - 30 * DAY_S)
    first: TimeStats = _by_model(stats)["ollama:a"].time
    # Of its two runs, the one stopped by hand recorded no model call and is left out.
    assert first.timed_runs == 1
    # The step a stop cut off after 300 s counts in the seconds, not in how fast a step is answered.
    assert first.model_seconds == pytest.approx(320.5)
    assert (first.step_seconds_median, first.step_seconds_p90) == (2.5, 10.0)
    assert first.compaction_seconds == pytest.approx(4.0)
    assert first.side_call_seconds == pytest.approx(4.5)
    assert first.cached_tokens == 150
    # 150 cached of the 600 input tokens of the six calls that answered (the cut step served none).
    assert first.cached_share == pytest.approx(0.25)
    # Item 1218: 450 of them fresh, and weighed as billed, 450 + 0.1 * 150 = 465.
    assert first.fresh_tokens == 450
    assert first.weighted_tokens == pytest.approx(465.0)
    second: TimeStats = _by_model(stats)["ollama:b"].time
    assert (second.timed_runs, second.step_seconds_median, second.step_seconds_p90) == (1, 7.0, 7.0)


def test_the_acts_the_slowdown_curve_and_the_sites_come_from_the_counted_events(database: Path) -> None:
    stats: RunStatistics = collect_statistics(database, time.time() - 30 * DAY_S)
    first: ModelStats = _by_model(stats)["ollama:a"]
    # The three act results recorded without their steps are left out; of the three counted, two carried one step.
    assert first.acts == ActStats(acts=3, single=2, failed=1, seconds_median=2.0)
    assert [(band.first, band.last, band.steps, band.seconds_median, band.tokens_median) for band in first.bands] == [
        (1, 5, 1, 1.5, None),
        (6, 10, 1, 4.0, None),
        (11, 20, 1, 9.0, 12000),
    ]
    assert _by_model(stats)["ollama:b"].acts == ActStats(acts=0, single=0, failed=0, seconds_median=None)
    assert _by_model(stats)["ollama:b"].bands == ()
    assert [(entry.site, entry.acts.acts, entry.acts.single, entry.acts.failed) for entry in stats.sites] == [
        ("x.com", 2, 1, 0),
        ("Safari", 1, 1, 1),
    ]


@pytest.mark.parametrize("tool", sorted(ACT_TOOLS))
async def test_the_calls_of_every_act_tool_are_counted(tmp_path: Path, tool: str) -> None:
    """Item 4093: Safari's batches were an act by name and missing from the counts, which named two tools."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    thread = await store.create_thread("t", "test")
    run: RunRecord = await _run(store, thread.id, "ollama:a", "done", "answer", 1, 10)
    await _events(store, run.id, [_act_result(tool, "shop.example", 1, True, 2.0)])
    await store.close()
    stats: RunStatistics = collect_statistics(tmp_path / "dot.sqlite3", time.time() - DAY_S)
    assert _by_model(stats)["ollama:a"].acts == ActStats(acts=1, single=1, failed=0, seconds_median=2.0)
    assert [(entry.site, entry.acts.acts) for entry in stats.sites] == [("shop.example", 1)]


def test_tool_health_lists_the_highest_failure_rate_first_and_names_the_share(database: Path) -> None:
    tools: tuple[ToolStats, ...] = collect_statistics(database, time.time() - 30 * DAY_S).tools
    lines: list[str] = render_tool_health(tools)
    assert "fail %" in lines[1]
    names: list[str] = [line.split()[0] for line in lines[2:]]
    assert names[:3] == ["web_fetch", "web_search", "desktop_act"]
    web_fetch: str = next(line for line in lines if line.split()[0] == "web_fetch")
    assert "100 %" in web_fetch
    assert "4" in web_fetch


def test_stats_by_tool_shows_only_the_tool_health_table(database: Path) -> None:
    stats: RunStatistics = collect_statistics(database, time.time() - 30 * DAY_S)
    lines: list[str] = render_stats(stats, 30, "tool")
    assert any("Tool health" in line for line in lines)
    assert not any("Sites" in line for line in lines)
    assert not any("how they ended" in line for line in lines)


def test_the_tools_are_listed_slowest_first_with_their_wait_at_the_gate(database: Path) -> None:
    tools: tuple[ToolStats, ...] = collect_statistics(database, time.time() - 30 * DAY_S).tools
    assert [(entry.tool, entry.calls, entry.failed) for entry in tools] == [
        ("delegate", 1, 0),
        ("browser_act", 5, 1),
        ("shell", 6, 4),
        ("desktop_act", 1, 1),
        ("web_fetch", 4, 4),
        ("read_file", 1, 0),
        ("web_search", 2, 2),
    ]
    browser: ToolStats = tools[1]
    assert (browser.seconds_total, browser.seconds_median, browser.waited_s) == (14.0, 2.0, 1.5)
    assert tools[2].waited_s == 8.0


def test_the_cause_of_a_failure_is_read_from_its_first_line() -> None:
    assert failure_cause("web_fetch", "web_fetch got HTTP 404 from https://x.test/a.\nmore") == "not_found"
    assert failure_cause("web_fetch", "the host name could not be resolved | context={}") == "not_found"
    assert failure_cause("web_fetch", "web_fetch got HTTP 429 from https://x.test/a.") == "throttled"
    assert (
        failure_cause("web_search", "DuckDuckGo answered with a page that has no results and no empty-result notice")
        == "throttled"
    )
    assert failure_cause("web_fetch", "web_fetch got HTTP 401 from https://x.test/a.") == "blocked"
    assert failure_cause("web_crawl", "the request failed in transit | context={}") == "transit"
    assert failure_cause("web_fetch", "web_fetch got HTTP 500 from https://x.test/a.") == "other"
    # The cause of a refused call is its arguments, whatever the tool; a shell failure is no web failure.
    assert failure_cause("shell", "Invalid arguments for shell: command: Field required.") == "rejected_arguments"
    assert failure_cause("shell", "web_fetch got HTTP 404 (quoted by a command)") == "other"


def test_the_costs_of_one_run_are_read_the_same_way(database: Path) -> None:
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        run_id, created_at = connection.execute(
            "SELECT id, created_at FROM runs WHERE model = 'ollama:a' AND steps = 3"
        ).fetchone()
    costs: RunCosts = collect_run_costs(database, run_id, created_at + 600)
    assert (costs.run_id, costs.status, costs.stats.model, costs.stats.runs, costs.stats.steps) == (
        run_id,
        "done",
        "ollama:a",
        1,
        3,
    )
    # A finished run's minutes run to its end, which the fixture set right after its creation.
    assert costs.minutes < 1.0
    assert costs.stats.compaction.compactions == 1 and costs.stats.web.not_found == 2
    assert costs.tool_seconds == pytest.approx(45.95) and costs.waited_s == pytest.approx(1.5)
    assert costs.tools[0].tool == "delegate"
    with pytest.raises(StoreError):
        collect_run_costs(database, "run_none", created_at)
    lines: list[str] = render_run_costs(costs)
    assert lines[0].startswith(f"Run {run_id} (done) on ollama:a: ") and "3 steps" in lines[0]
    assert f"  tool calls took {45.95:.1f} s, of which 1.5 s at the gate" in lines


def test_the_nearest_rank_is_a_value_that_occurred() -> None:
    assert nearest_rank([], 0.9) is None
    assert nearest_rank([4.0], 0.9) == 4.0
    assert nearest_rank([float(value) for value in range(1, 11)], 0.9) == 9.0
    assert nearest_rank([5.0, 1.0, 3.0], 0.5) == 3.0


def test_reading_the_statistics_changes_nothing_in_the_database(database: Path) -> None:
    before: bytes = database.read_bytes()
    collect_statistics(database, 0.0)
    assert database.read_bytes() == before


def test_a_database_that_is_not_there_is_reported_not_created(tmp_path: Path) -> None:
    missing: Path = tmp_path / "none.sqlite3"
    with pytest.raises(StoreError):
        collect_statistics(missing, 0.0)
    assert not missing.exists()


def test_the_statistics_are_rendered_per_model_in_plain_words(database: Path) -> None:
    stats: RunStatistics = collect_statistics(database, time.time() - 30 * DAY_S)
    lines: list[str] = render_stats(stats, 30, "all")
    text: str = "\n".join(lines)
    assert lines[0] == "3 runs in the last 30 days."
    assert "ollama:a: 2 runs" in text
    assert "finished 1, stopped" in text
    assert (
        "15 calls, 10 failed (67 %), 1 with arguments that were not valid JSON, 2 refused for arguments that did not "
        "fit (a turn lost each)"
    ) in text
    assert "stalls 1, compactions 1 (25.0 per 100 steps, 4.0 s, 1 % of the model time)" in text
    assert "web failures: not found 2, throttled 1, blocked 1, in transit 1, other 0" in text
    assert "delegated runs 1, waited 30.0 s for them" in text
    assert "acts: 3 calls, 67 % with one step, 33 % failed, median 2.0 s" in text
    assert "by step number: 1-5 1.5 s (1), 6-10 4.0 s (1), 11-20 9.0 s / 12.0 k tokens (1)" in text
    assert "acts: none counted" in text
    time_row: str = next(line for line in lines if line.strip().startswith("ollama:a ") and "of 2" in line)
    assert time_row.split() == [
        "ollama:a",
        "1",
        "of",
        "2",
        "320.5",
        "2.5",
        "10.0",
        "4.0",
        "4.5",
        "150",
        "25",
        "%",
        "450",
        "465",
    ]
    assert "1 runs recorded no model calls" in text
    assert "* weighted: fresh input plus cached input at 0.1 of a fresh token" in text
    tool_row: str = next(line for line in lines if line.strip().startswith("browser_act"))
    assert tool_row.split() == ["browser_act", "5", "1", "14.0", "2.0", "1.5"]
    site_row: str = next(line for line in lines if line.strip().startswith("x.com"))
    # The one finished run that acted on x.com ended done (item 308).
    assert site_row.split() == ["x.com", "2", "50", "%", "0", "%", "2.5", "1", "100", "%"]
    today: str = datetime.now().date().isoformat()
    assert f"  {today}     1 runs  100 % done" in lines
    assert render_stats(stats, 30, "site")[2].startswith("Sites, from the browser and desktop act calls")
    assert not any(line.startswith("Sites") for line in render_stats(stats, 30, "model"))
    empty: RunStatistics = RunStatistics(models=(), tools=(), sites=(), days=(), channels=(), learning=NO_LEARNING)
    assert render_stats(empty, 7, "all") == ["No runs in the last 7 days."]


def test_each_site_counts_the_finished_runs_that_acted_there_and_the_days_show_the_trend() -> None:
    """Item 308: per site, the finished runs that made an act call there and how many ended done; per day, the same for
    every site, the oldest day first. A run at work counts once it ends; a call that named no site counts nowhere."""
    noon: float = datetime(2026, 10, 14, 12, 0).timestamp()
    # Rows of the runs query: model, status, result, steps, input and output tokens, id, started, finished.
    runs: list[tuple[object, ...]] = [
        ("m", "done", "", 1, 0, 0, "run_1", noon, noon + 60),
        ("m", "failed", "", 1, 0, 0, "run_2", noon, noon + 60),
        ("m", "done", "", 1, 0, 0, "run_3", noon + DAY_S, noon + DAY_S + 60),
        ("m", "running", "", 1, 0, 0, "run_4", noon + DAY_S, None),
        ("m", "done", "", 1, 0, 0, "run_5", noon + DAY_S, noon + DAY_S + 60),
        ("m", "done", "", 1, 0, 0, "run_6", noon + DAY_S, noon + DAY_S + 60),
    ]
    acted: list[tuple[object, ...]] = [
        ("run_1", "x.com", 2),
        ("run_1", "Notes", 1),
        ("run_2", "x.com", 3),
        ("run_3", "x.com", 1),
        ("run_4", "x.com", 1),
        ("run_5", None, 1),
        ("run_6", "", 1),
    ]
    assert site_outcomes(runs, acted) == {
        "x.com": SiteOutcomes(runs=3, done=2),
        "Notes": SiteOutcomes(runs=1, done=1),
    }
    assert day_outcomes(runs, acted) == (
        DayOutcomes(day="2026-10-14", runs=2, done=1),
        DayOutcomes(day="2026-10-15", runs=1, done=1),
    )


def _act(site: str) -> tuple[str, JsonObject]:
    return "tool_result", {
        "call_id": "a",
        "tool": "browser_act",
        "ok": True,
        "text": "",
        "images": [],
        "seconds": 1.0,
        "site": site,
        "steps": 1,
    }


async def test_the_learning_section_scores_the_notes_handed_to_runs_and_compares_the_playbook_runs(
    tmp_path: Path,
) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    thread = await store.create_thread("t", "test")
    note = await store.add_memory("Log in before the search.", [], "run_earlier", None, None, False)
    reader: RunRecord = await _run(store, thread.id, "ollama:a", "done", "answer", 3, 300)
    await store.mark_memories_used(reader.id, [note.id], time.time(), "start")
    await store.close_memory_uses(reader.id, "done")
    await _events(
        store,
        reader.id,
        [
            ("tool_call", {"call_id": "s", "tool": "skill", "args": {"name": "playbook-x-com"}}),
            _act("x.com"),
            _act("x.com"),
        ],
    )
    other: RunRecord = await _run(store, thread.id, "ollama:a", "failed", "no", 5, 500)
    await store.mark_memories_used(other.id, [note.id], time.time(), "search")
    await store.close_memory_uses(other.id, "failed")
    await _events(store, other.id, [_act("x.com"), _act("x.com"), _act("x.com"), _act("x.com"), _act("Safari")])
    await store.close()
    stats: RunStatistics = collect_statistics(tmp_path / "dot.sqlite3", time.time() - DAY_S)
    learning: LearningStats = stats.learning
    assert learning.runs_handed_notes == 2
    assert learning.notes == (NoteScore(memory_id=note.id, handed=2, done=1),)
    assert learning.runs_reading_playbooks == 1
    assert len(learning.comparisons) == 1
    comparison: PlaybookComparison = learning.comparisons[0]
    assert comparison.host == "x.com"
    assert comparison.read.runs == 1 and comparison.read.acts_per_run == 2.0
    assert comparison.unread.runs == 1 and comparison.unread.acts_per_run == 4.0
    lines: list[str] = render_learning(learning)
    assert lines[0] == "Learning"
    assert lines[1] == f"  notes handed to 2 runs; {note.id} to 2 (1 done)"
    assert lines[2] == "  playbooks: read by 1 runs"
    assert lines[3].startswith("  x.com: with its playbook 1 runs, 2.0 acts and ")


async def test_a_note_is_scored_by_how_the_runs_handed_it_ended(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    thread = await store.create_thread("t", "test")
    note = await store.add_memory("A note.", [], "run_earlier", None, None, False)
    assert await store.memory_scores([note.id], 0.0) == {}
    done: RunRecord = await _run(store, thread.id, "ollama:a", "done", "answer", 1, 10)
    await store.mark_memories_used(done.id, [note.id], time.time(), "start")
    await store.mark_memories_used(done.id, [note.id], time.time(), "live")
    await store.close_memory_uses(done.id, "done")
    working: RunRecord = await store.create_run(
        thread.id, "goal", "task", "ollama:a", None, "test", "medium", "standard", None, "ask", False, None, None
    )
    await store.mark_memories_used(working.id, [note.id], time.time(), "search")
    assert await store.memory_scores([note.id], 0.0) == {note.id: MemoryScore(handed=2, done=1, failed=0)}
    assert (await store.get_memory(note.id)).used_count == 3
    await store.close()


async def test_the_scores_of_the_notes_a_run_was_handed_are_kept_with_its_end_or_not_at_all(tmp_path: Path) -> None:
    """Item 183: the scores of a run's notes are part of the one write of its end (item 179): an end the database
    refuses scores nothing, and the end stored later scores them."""
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "screenshots")
    thread = await store.create_thread("t", "test")
    note = await store.add_memory("A note.", [], "run_earlier", None, None, False)
    run: RunRecord = await store.create_run(
        thread.id, "goal", "task", "ollama:a", None, "test", "medium", "standard", None, "ask", False, None, None
    )
    await store.mark_memories_used(run.id, [note.id], time.time(), "start")
    connection: sqlite3.Connection = sqlite3.connect(database)
    connection.execute(
        "CREATE TRIGGER refuse_ends BEFORE INSERT ON events WHEN NEW.kind = 'run_finished'"
        " BEGIN SELECT RAISE(ABORT, 'database or disk is full'); END"
    )
    connection.commit()
    with pytest.raises(StoreError, match="the database refused the write"):
        await store.end_run(run.id, "done", "answer", {"status": "done", "result": "answer"})
    assert (await store.get_run(run.id)).status == "queued"
    assert await store.memory_scores([note.id], 0.0) == {note.id: MemoryScore(handed=1, done=0, failed=0)}
    connection.execute("DROP TRIGGER refuse_ends")
    connection.commit()
    connection.close()
    await store.end_run(run.id, "done", "answer", {"status": "done", "result": "answer"})
    assert await store.memory_scores([note.id], 0.0) == {note.id: MemoryScore(handed=1, done=1, failed=0)}
    await store.close()


async def test_a_deleted_chat_leaves_its_runs_numbers_in_the_ledger_and_the_statistics_still_count_them(
    tmp_path: Path,
) -> None:
    """Item 1323: deleting a chat deletes its runs with their words, and keeps one row of numbers per run (no goal, no
    answer), so that how the runs ended and what they cost is still counted."""
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        thread = await store.create_thread("t", "schedule")
        await store.link_schedule_thread(thread.id, "sch_daily")
        run: RunRecord = await _run(store, thread.id, "ollama:a", "done", "the secret answer", 7, 7000)
        await _events(
            store,
            run.id,
            [
                ("tool_call", {"tool": "shell"}),
                ("tool_call", {"tool": "shell"}),
                ("tool_result", {"tool": "shell", "ok": True, "seconds": 1.0}),
                ("tool_result", {"tool": "shell", "ok": False, "seconds": 1.0}),
                ("stall", {}),
                ("compacted", {}),
            ],
        )
        assert await store.delete_threads([thread.id]) == [thread.id]
    finally:
        await store.close()
    connection: sqlite3.Connection = sqlite3.connect(database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        row = connection.execute(
            "SELECT source, model, status, steps, input_tokens, schedule_id, tool_calls, tool_errors FROM run_ledger"
        ).fetchall()
        columns: list[str] = [column[1] for column in connection.execute("PRAGMA table_info(run_ledger)").fetchall()]
    finally:
        connection.close()
    assert row == [("test", "ollama:a", "done", 7, 7000, "sch_daily", 2, 1)]
    assert "goal" not in columns and "result" not in columns
    stats: RunStatistics = collect_statistics(database, time.time() - DAY_S)
    counted: ModelStats = _by_model(stats)["ollama:a"]
    assert (counted.runs, counted.steps, counted.input_tokens) == (1, 7, 7000)
    assert (counted.tool_calls, counted.tool_errors) == (2, 1)
    assert (counted.stalls, counted.compaction.compactions) == (1, 1)


async def test_an_old_run_without_a_stored_end_reason_keeps_how_it_ended_after_its_chat_is_deleted(
    tmp_path: Path,
) -> None:
    """A run stored before end reasons were kept is classified by its answer, which the delete removes: the ledger keeps
    the reason read from it (the pre-push review of item 1323)."""
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        thread = await store.create_thread("t", "test")
        run: RunRecord = await _run(store, thread.id, "ollama:a", "failed", RESULT_STALLED, 4, 4000)
    finally:
        await store.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.execute("UPDATE runs SET end_reason = NULL WHERE id = ?", (run.id,))
        old.commit()
    finally:
        old.close()
    store = await Store.open(database, tmp_path / "images")
    try:
        await store.delete_threads([thread.id])
    finally:
        await store.close()
    stats: RunStatistics = collect_statistics(database, time.time() - DAY_S)
    assert [(count.ending, count.runs) for count in _by_model(stats)["ollama:a"].endings] == [("stalled", 1)]


async def test_a_check_that_could_not_run_is_counted_apart_from_a_refusal_even_for_an_older_run(
    tmp_path: Path,
) -> None:
    """Item 1402: `dotx stats` said "refused by the goal check" of runs no model had judged. Closed with the note of a
    check that could not run, a run is counted as such; a run stored as a refusal before the difference is read again
    from its note; a real refusal stays one."""
    path: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(path, tmp_path / "screenshots")
    thread = await store.create_thread("t", "test")
    unavailable: str = f"the work{GOAL_CHECK_MARK}{GOAL_CHECK_UNAVAILABLE} (HTTP 429); this answer is not verified."
    await _run(store, thread.id, "ollama:a", "failed", unavailable, 3, 3000)
    await _run(store, thread.id, "ollama:a", "failed", f"the work{GOAL_CHECK_MARK}the goal is not reached.", 3, 3000)
    old: RunRecord = await _run(store, thread.id, "ollama:a", "failed", unavailable, 3, 3000)
    await store.close()
    stored: sqlite3.Connection = sqlite3.connect(path)
    try:
        stored.execute("UPDATE runs SET end_reason = 'goal_check_refused' WHERE id = ?", (old.id,))
        stored.commit()
    finally:
        stored.close()
    stats: RunStatistics = collect_statistics(path, time.time() - DAY_S)
    endings = _by_model(stats)["ollama:a"].endings
    assert sorted((count.ending, count.runs) for count in endings) == [
        ("goal_check_refused", 1),
        ("unavailable", 2),
    ]
    lines: list[str] = render_model(_by_model(stats)["ollama:a"])
    assert "goal check could not run (answer not verified) 2" in lines[1]
    assert "refused by the goal check 1" in lines[1]
