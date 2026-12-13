"""The timing harness's own offline checks (item 3031): the task sets are what they claim, every browser task's
read-back accepts the right end state and refuses a wrong, a missing and a doubled one, the counts and times are read
from events as the module says, and the table is made from the results file alone. No browser, no model, no Mac."""

import json
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from dotagent.evals.perf.browser_tasks import browser_tasks
from dotagent.evals.perf.mac_tasks import mac_tasks
from dotagent.evals.perf.play import _scripted_defaults
from dotagent.evals.perf.report import NotRun, Results, RunInfo, append, read, render
from dotagent.evals.perf.solver import ref_in
from dotagent.evals.perf.split import (
    FIRM_SAMPLES,
    Counts,
    Sample,
    Split,
    cost_usd,
    counts_of,
    duplicate_calls,
    first_useful_s,
    split_of,
    stat_of,
    tool_times,
)
from dotagent.evals.perf.types import BrowserTask, Expect, Finish, MacTask, Open
from dotagent.evals.perf.verify import plist_problems, read_plist, site_problems, window_problems
from dotagent.evals.site import serve_recording_site
from dotagent.evals.types import SiteRecord
from dotagent.store.models import EventRecord

BROWSER: tuple[BrowserTask, ...] = browser_tasks()
MAC: tuple[MacTask, ...] = mac_tasks()


def _post(address: str, path: str, fields: dict[str, str]) -> None:
    body: bytes = urllib.parse.urlencode(fields).encode()
    with urllib.request.urlopen(urllib.request.Request(address + path, data=body), timeout=10) as answer:
        answer.read()


def _get(address: str, path: str) -> str:
    with urllib.request.urlopen(address + path, timeout=10) as answer:
        return str(answer.read().decode())


def _play_expectation(task: BrowserTask, address: str, *, times: int = 1) -> None:
    for want in task.expect:
        for _ in range(times):
            _post(address, want.at, want.fields)


# --- the task sets ---


def test_the_browser_set_is_twenty_tasks_in_three_groups() -> None:
    assert [task.id for task in BROWSER] == [f"b{n:02d}" for n in range(1, 21)]
    groups: list[str] = [task.group for task in BROWSER]
    assert (groups.count("new"), groups.count("repeated"), groups.count("ui_changed")) == (10, 5, 5)


def test_a_repeated_or_changed_task_follows_a_new_one() -> None:
    by_id: dict[str, BrowserTask] = {task.id: task for task in BROWSER}
    for task in BROWSER:
        if task.group == "new":
            assert task.base is None
            continue
        assert task.base is not None and by_id[task.base].group == "new"
        base: BrowserTask = by_id[task.base]
        # The goal and the end state are the base's; a repeat is its pages again, a change is other pages.
        assert (task.goal, task.expect) == (base.goal, base.expect)
        assert (task.pages == base.pages) == (task.group == "repeated"), task.id


def test_the_mac_set_is_ten_tasks_in_three_groups() -> None:
    assert [task.id for task in MAC] == [f"m{n:02d}" for n in range(1, 11)]
    groups: list[str] = [task.group for task in MAC]
    assert (groups.count("new"), groups.count("repeated"), groups.count("ui_changed")) == (6, 2, 2)
    by_id: dict[str, MacTask] = {task.id: task for task in MAC}
    for task in MAC:
        assert (task.base is None) == (task.group == "new")
        if task.base is not None:
            base: MacTask = by_id[task.base]
            assert (task.kind, task.expected) == (base.kind, base.expected)
            assert (task.variant != base.variant) == (task.group == "ui_changed")


def test_every_plan_opens_pages_the_task_serves_and_ends_with_a_finish() -> None:
    for task in BROWSER:
        served: set[str] = {page.path for page in task.pages}
        opened: list[str] = [op.path for op in task.plan if isinstance(op, Open)]
        assert opened and set(opened) <= served, task.id
        assert isinstance(task.plan[-1], Finish)


def test_no_task_reaches_outside_the_machine() -> None:
    """Pages and goals name the local site, made-up addresses and nothing of the owner's."""
    forbidden: tuple[str, ...] = ("security ", "~/", "/Users/", "Library/", "keychain", "https://", "http://www")
    for task in (*BROWSER, *MAC):
        text: str = " ".join(
            [task.goal, *(getattr(task, "reference", ())), *(p.body for p in getattr(task, "pages", ()))]
        )
        assert not any(word in text for word in forbidden), task.id
    for task in MAC:
        assert all("{plist}" in command for command in task.reference), task.id


# --- the read-backs ---


@pytest.mark.parametrize("task", BROWSER, ids=lambda task: task.id)
def test_a_browser_task_is_judged_by_what_its_site_took(task: BrowserTask) -> None:
    with serve_recording_site(task.pages, task.endpoints) as served:
        for page in task.pages:
            assert "Not found" not in _get(served.address, page.path.split("?")[0] + "?q=x"), page.path
        # Nothing done: the task is not passed.
        assert site_problems(task.expect, served.taken())[0]
        _play_expectation(task, served.address)
        assert site_problems(task.expect, served.taken()) == ([], 0)
        # The same request again is a duplicate effect, and fails the read-back.
        _play_expectation(task, served.address)
        problems, extra = site_problems(task.expect, served.taken())
        assert problems and extra == len(task.expect)


def test_a_wrong_field_or_an_extra_request_fails_the_read_back() -> None:
    want: tuple[Expect, ...] = (Expect(at="/save", count=1, fields={"name": "Ada"}),)
    assert site_problems(want, [SiteRecord(path="/save", fields={"name": "Ada"})]) == ([], 0)
    assert site_problems(want, [SiteRecord(path="/save", fields={"name": "Ada", "x": "1"})])[0]
    assert site_problems(want, [SiteRecord(path="/save", fields={"name": "Bob"})])[0]
    assert site_problems(want, [SiteRecord(path="/other", fields={})])[0]


def test_a_preferences_file_must_hold_the_expected_keys_and_no_more() -> None:
    expected = {"tags": ["alpha", "beta"], "n": 3}
    assert plist_problems({"tags": ["alpha", "beta"], "n": 3}, expected) == []
    assert plist_problems({"tags": ["beta", "alpha"], "n": 3}, expected)
    assert plist_problems({"tags": ["alpha", "beta"], "n": 3, "extra": 1}, expected)
    assert plist_problems({"tags": ["alpha", "beta"]}, expected)


def test_defaults_output_is_read_as_a_dictionary() -> None:
    xml: bytes = b'<?xml version="1.0"?><plist version="1.0"><dict><key>a</key><integer>2</integer></dict></plist>'
    assert read_plist(xml) == {"a": 2}
    with pytest.raises(ValueError, match="dictionary"):
        read_plist(b'<?xml version="1.0"?><plist version="1.0"><array/></plist>')


def test_the_window_must_log_exactly_one_save_with_the_expected_fields(tmp_path: Path) -> None:
    log: Path = tmp_path / "events.jsonl"
    expected = {"name": "Ada", "enabled": True, "count": 2}
    lines: list[dict[str, object]] = [{"event": "ready"}, {"event": "counted", "count": 1}]
    log.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert window_problems(log, expected) == ["the window logged 0 saves, the task needs 1"]
    saved: dict[str, object] = {"event": "saved", "name": "Ada", "enabled": True, "count": 2}
    log.write_text(log.read_text(encoding="utf-8") + json.dumps(saved) + "\n", encoding="utf-8")
    assert window_problems(log, expected) == []
    log.write_text(log.read_text(encoding="utf-8") + json.dumps({**saved, "count": 3}) + "\n", encoding="utf-8")
    assert window_problems(log, expected)


def test_the_defaults_reference_is_played_command_by_command() -> None:
    chain: list[tuple[MacTask, Path]] = [(MAC[1], Path("/tmp/x.plist"))]
    provider = _scripted_defaults(chain)
    assert provider.name == "ollama"


# --- the solver ---


def test_the_solver_finds_a_ref_by_role_and_name() -> None:
    page: str = '- textbox "Full name" [ref=f1e6]\n- button "Send" [ref=f1e9]\n- button "Send later" [ref=f1e10]'
    assert ref_in(page, 'textbox "Full name"') == "f1e6"
    assert ref_in(page, 'button "Send"') == "f1e9"
    assert ref_in(page, 'button "Cancel"') is None


# --- the numbers ---


def _event(kind: str, number: int, ts: float = 0.0, **data: object) -> EventRecord:
    return EventRecord.model_validate({"id": number, "run_id": "r", "ts": ts, "kind": kind, "data": data})


def _run_events() -> list[EventRecord]:
    act = {"steps": [{"action": "click", "ref": "e1"}]}
    return [
        _event("model_call", 1, purpose="step", seconds=2.0, input_tokens=100, output_tokens=10, cached_tokens=40),
        _event("tool_call", 2, tool="browser_act", args=act, call_id="a"),
        _event(
            "tool_result",
            3,
            10.5,
            tool="browser_act",
            call_id="a",
            ok=True,
            ran=True,
            seconds=1.0,
            ran_s=0.8,
            waited_s=0.1,
            text="Welcome page",
            tally={"failed": 1, "contradicted": 1},
        ),
        _event("model_call", 4, purpose="review", seconds=0.5, input_tokens=50, output_tokens=5, cached_tokens=0),
        _event("model_call", 5, purpose="step", seconds=1.5, input_tokens=120, output_tokens=12, cached_tokens=100),
        _event("tool_call", 6, tool="browser_act", args=act, call_id="b"),
        _event("tool_result", 7, 11.0, tool="browser_act", call_id="b", ok=False, ran=True, seconds=0.5, ran_s=0.4),
        _event("approval_requested", 8),
        _event("tool_call", 9, tool="ask_user", args={}, call_id="c"),
    ]


def test_the_wall_time_is_split_by_what_the_events_record() -> None:
    split: Split = split_of(_run_events(), 6.0)
    assert (split.model_s, split.tool_s, split.approval_s) == (4.0, 1.2, 0.1)
    assert split.around_s == pytest.approx(0.2)
    assert split.other_s == pytest.approx(0.5)
    # Never below zero: more recorded than wall time leaves no "other".
    assert split_of(_run_events(), 1.0).other_s == 0.0


def test_each_tools_seconds_are_kept_per_call() -> None:
    assert tool_times(_run_events()) == {"browser_act": (0.8, 0.4)}


def test_the_counts_come_from_the_events() -> None:
    counts: Counts = counts_of(_run_events())
    assert counts.turns == 2
    assert (counts.input_tokens, counts.output_tokens, counts.cached_tokens) == (270, 27, 140)
    assert counts.wrong_targets == 2
    assert counts.interventions == 2
    assert counts.tool_calls == 3


def test_a_repeated_acting_call_counts_only_after_the_first_went_through() -> None:
    events: list[EventRecord] = _run_events()
    # Call b repeats call a, which went through.
    assert duplicate_calls(events) == 1
    # A retry of a call that failed is not a duplicate.
    retried: list[EventRecord] = [
        e if e.id != 3 else _event("tool_result", 3, tool="browser_act", call_id="a", ok=False) for e in events
    ]
    assert duplicate_calls(retried) == 0


def test_the_first_useful_result_is_the_first_one_that_went_through_and_holds_the_marker() -> None:
    events: list[EventRecord] = _run_events()
    assert first_useful_s(events, "Welcome", 10.0) == 0.5
    assert first_useful_s(events, "nothing like this", 10.0) is None
    assert first_useful_s(events, "", 10.0) == 0.5


def test_a_95th_percentile_is_firm_only_with_enough_samples() -> None:
    few = stat_of([1.0, 2.0, 3.0, 4.0, 100.0])
    assert (few.n, few.median, few.p95, few.firm) == (5, 3.0, 100.0, False)
    many = stat_of([float(n) for n in range(1, FIRM_SAMPLES + 1)])
    assert (many.median, many.p95, many.firm) == (10.5, 19.0, True)
    assert stat_of([]).median is None


def test_cost_needs_a_price() -> None:
    counts = Counts(
        turns=1,
        tool_calls=1,
        input_tokens=1_000_000,
        output_tokens=100_000,
        cached_tokens=500_000,
        wrong_targets=0,
        duplicate_calls=0,
        interventions=0,
    )
    assert cost_usd(counts, None) is None
    assert cost_usd(counts, (3.0, 15.0, 0.3)) == pytest.approx(1.5 + 0.15 + 1.5)


# --- the table ---


def _sample(task_id: str, group: str, wall: float, *, passed: bool = True, failure: str = "") -> Sample:
    return Sample.model_validate(
        {
            "task_id": task_id,
            "surface": "browser",
            "group": group,
            "attempt": 1,
            "model": "offline solver",
            "passed": passed,
            "status": "done" if passed else "failed",
            "cut": "none",
            "failure": failure,
            "prior": group != "new",
            "wall_s": wall,
            "first_useful_s": wall / 2,
            "verified_finish_s": wall if passed else None,
            "split": {"model_s": 0.0, "tool_s": wall * 0.9, "approval_s": 0.0, "around_s": 0.0, "other_s": wall * 0.1},
            "counts": {
                "turns": 3,
                "tool_calls": 3,
                "input_tokens": 3000,
                "output_tokens": 150,
                "cached_tokens": 0,
                "wrong_targets": 0,
                "duplicate_calls": 0,
                "interventions": 0,
            },
            "duplicate_effects": 0,
            "cost_usd": None,
            "tools": {"browser_open": [wall * 0.3], "browser_act": [wall * 0.6]},
        }
    )


def test_the_table_keeps_a_failed_run_and_shows_a_small_p95_as_a_dash(tmp_path: Path) -> None:
    path: Path = tmp_path / "results.jsonl"
    info = RunInfo(
        started_at="2026-12-09 12:00 UTC",
        machine="x86_64 Linux",
        os="Linux",
        python="3.13",
        cpus=4,
        model="m",
        offline=True,
        commit="abc1234",
        browser="Chrome 158",
        approvals="yolo",
        samples_per_task=1,
    )
    append(path, "info", info)
    for wall in (1.0, 2.0, 3.0):
        append(path, "sample", _sample("b01", "new", wall))
    append(path, "sample", _sample("b02", "new", 9.0, passed=False, failure="the site took 0 requests"))
    append(path, "not_run", NotRun(surface="mac", tasks=("m01",), reason="this machine is Linux"))
    results: Results = read(path)
    assert len(results.samples) == 4 and len(results.not_run) == 1
    text: str = render(results)
    assert "b02 run 1" in text and "the site took 0 requests" in text
    assert "3/4" in text
    assert "mac m01: this machine is Linux" in text
    assert "| browser_act | 4 | 9.00 | 67% | 1.50 | - |" in text
    assert "abc1234" in text and "no model service" in text
    # Four runs: the median of the verified finishes is shown with its count, the 95th percentile is not.
    row: str = next(line for line in text.splitlines() if line.startswith("| browser | new"))
    assert "2.00 (n=3)" in row and row.split("|")[-2].strip() == "-"
