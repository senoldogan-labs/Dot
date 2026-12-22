"""Item 2736: the three audit findings of saved browser actions (#1853, #1854, #1867) through the tools that
save and replay them, not their helpers alone: the real ``browser_action_save`` and ``browser_action_run``, the real
store in a throwaway home, and the gate's own tally. Only the run's browser session and its executor's nested calls are
stood in for, as they are someone else's module: a replay is read by the calls it makes and the action it writes.
"""

import asyncio
import json
import re
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.browser.site_action_store import site_actions_dir, write_next
from dotagent.browser.site_actions import (
    Draft,
    Locator,
    SiteAction,
    TrailEntry,
    action_of,
    healed,
    trail_entry,
)
from dotagent.browser.site_trail import PeekedLines, SiteTrail
from dotagent.browser.snapshot import SnapshotLine, parse_snapshot
from dotagent.browser.types import Step
from dotagent.codemode.inner import NestedResult
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ToolInputError
from dotagent.core.outcomes import StepTally
from dotagent.core.types import JsonObject
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.tools.base import PreparedCall, RegisteredTool, ToolResult
from dotagent.tools.browser_actions import (
    _Fix,
    _fix_locator,
    _moved_text,
    _replayed_result,
    _unhealed_result,
    build_browser_action_tools,
)
from dotagent.tools.context import ToolContext

_ROWS: str = """- main:
  - heading "Rows" [level=1]
  - list "Rows":
    - button "Open" [ref=e13]
    - button "Open" [ref=e14]"""

_START: str = "http://127.0.0.1:8123/rows?x=1#top"
_AFTER: str = "http://127.0.0.1:8123/rows/done"


def _lines(text: str) -> tuple[SnapshotLine, ...]:
    return parse_snapshot(text)


def _draft(name: str) -> Draft:
    return Draft(
        name=name,
        description="Opens a row",
        params={},
        run_id="run_2736",
        tainted=False,
        created_at=1.0,
    )


def _saved(root: Path, name: str, page: str, steps: list[Step]) -> SiteAction:
    """The action a run saves after those steps went through on ``page``, as :func:`trail_entry` records them."""
    entry = trail_entry(steps, _lines(page), (_START, _AFTER), (), frozenset())
    return write_next(root, action_of([entry], _draft(name), 1))


class _Browser:
    """The run's browser session as a replay reads it: the tab's address and the lines of its last view."""

    def __init__(self, url: str, lines: tuple[SnapshotLine, ...]) -> None:
        self._url: str = url
        self._lines: tuple[SnapshotLine, ...] = lines
        self.site_trail: SiteTrail = SiteTrail()

    def current_url(self, thread_id: str) -> str:
        return self._url

    def peek_lines(self, thread_id: str) -> PeekedLines:
        return PeekedLines(url=self._url, lines=self._lines, partial=False)

    def held_back(self, thread_id: str, text: str) -> str:
        return text

    def holds_back(self, thread_id: str) -> bool:
        return False

    def mask_held(self, thread_id: str, error: Exception) -> None:
        return None


class _Nested:
    """The run's own nested calls, recorded: the executor's place, which a replay makes its browser calls through."""

    def __init__(self, tally: StepTally | None = None) -> None:
        self.calls: list[tuple[str, JsonObject]] = []
        self._tally: StepTally | None = tally

    def specs(self) -> Mapping[str, object]:
        return {name: object() for name in ("browser_open", "browser_snapshot", "browser_act")}

    async def call(self, name: str, arguments: JsonObject) -> NestedResult:
        self.calls.append((name, arguments))
        return NestedResult(
            text=f"{name} answered",
            images=(),
            is_error=False,
            untrusted=True,
            refused=False,
            seconds=0.0,
            waited_s=0.0,
            reached_tool=True,
            tally=self._tally if name == "browser_act" else None,
            flags=(),
        )


def _ctx(browser: _Browser, workspace: Path, *, nested: _Nested | None = None, cap: int = 8) -> ToolContext:
    config: AppConfig = load_default_config()
    capped: AppConfig = config.model_copy(
        update={"browser": config.browser.model_copy(update={"max_batch_steps": cap})}
    )
    runtime: Any = SimpleNamespace(config=capped, desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)))
    return ToolContext(
        runtime=cast(Any, runtime),
        browser=cast(Any, browser),
        run_id="run_2736",
        agent_id=None,
        thread_id="thr_2736",
        mode="task",
        approvals="ask",
        questions="leave",
        workspace=workspace,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=20_000,
        facts=cast(Any, lambda: None),
        nested=cast(Any, nested),
    )


def _tool(name: str) -> RegisteredTool:
    return next(tool for tool in build_browser_action_tools() if tool.spec.name == name)


async def test_a_replay_never_clicks_the_one_button_left_of_two_that_were_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1853: the second of two identical buttons was saved; with the second gone, the replay stops, it does not click
    the one that is left."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    action: SiteAction = _saved(site_actions_dir(), "open-second", _ROWS, [Step(action="click", ref="e14")])
    target = action.batches[0].steps[0].target
    assert target is not None
    assert (target.nth, target.count) == (1, 2)
    shrunk: str = _ROWS.replace('    - button "Open" [ref=e14]', "")
    nested: _Nested = _Nested()
    browser: _Browser = _Browser(_START, _lines(shrunk))
    tool: RegisteredTool = _tool("browser_action_run")
    prepared: PreparedCall = await tool.prepare(
        {"site": "127.0.0.1", "name": "open-second", "params": {}}, _ctx(browser, tmp_path, nested=nested)
    )
    result = await prepared.run(_ctx(browser, tmp_path, nested=nested))
    assert [name for name, _ in nested.calls] == ["browser_snapshot", "browser_snapshot"], nested.calls
    assert not result.is_error
    assert "is NOT done" in result.text
    assert "did not find its element" in result.text


async def test_a_replay_takes_a_batch_as_through_only_when_the_tally_counts_every_saved_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1854: the nested browser_act cut a two-step batch to one and answered a clean tally of one; the replay stops
    there, does not run the batch after it, and does not audit the action as run."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    page: tuple[SnapshotLine, ...] = _lines(_ROWS)
    two: TrailEntry = trail_entry(
        [Step(action="click", ref="e13"), Step(action="click", ref="e14")], page, (_START, _START), (), frozenset()
    )
    one: TrailEntry = trail_entry([Step(action="click", ref="e13")], page, (_START, _START), (), frozenset())
    write_next(site_actions_dir(), action_of([two, one], _draft("open-twice"), 1))
    nested: _Nested = _Nested(StepTally(verified=1, contradicted=0, uncertain=0, not_checked=0, failed=0))
    browser: _Browser = _Browser(_START, page)
    tool: RegisteredTool = _tool("browser_action_run")
    prepared: PreparedCall = await tool.prepare(
        {"site": "127.0.0.1", "name": "open-twice", "params": {}}, _ctx(browser, tmp_path, nested=nested)
    )
    result = await prepared.run(_ctx(browser, tmp_path, nested=nested))
    assert [name for name, _ in nested.calls] == ["browser_snapshot", "browser_act"], nested.calls
    assert result.is_error
    assert "failed at batch 1" in result.text
    audit_path = site_actions_dir() / "127.0.0.1" / "open-twice" / "audit.jsonl"
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(raw)["event"] for raw in lines if raw.strip()] == ["failed"]


async def test_a_replay_refuses_a_saved_batch_the_batch_cap_would_cut_before_it_sends_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1854: a two-step batch saved under a larger cap, replayed under a cap of one, is refused before any step."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    _saved(
        site_actions_dir(),
        "open-then-open",
        _ROWS,
        [Step(action="click", ref="e13"), Step(action="click", ref="e14")],
    )
    nested: _Nested = _Nested(StepTally(verified=1, contradicted=0, uncertain=0, not_checked=0, failed=0))
    browser: _Browser = _Browser(_START, _lines(_ROWS))
    tool: RegisteredTool = _tool("browser_action_run")
    prepared: PreparedCall = await tool.prepare(
        {"site": "127.0.0.1", "name": "open-then-open", "params": {}}, _ctx(browser, tmp_path, nested=nested, cap=1)
    )
    result = await prepared.run(_ctx(browser, tmp_path, nested=nested, cap=1))
    assert nested.calls == [], nested.calls
    assert result.is_error
    assert "was not started" in result.text
    assert "has 2 steps and a browser_act runs at most 1" in result.text


async def test_a_save_refuses_a_step_whose_name_a_locator_could_not_keep_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1867: a button whose accessible name is longer than a locator keeps is refused at the save, with its reason."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    long_name: str = "Pay " + "x" * 197
    page: str = f'- main:\n  - button "{long_name}" [ref=e2]'
    browser: _Browser = _Browser(_START, _lines(page))
    browser.site_trail.note(
        "thr_2736",
        trail_entry(
            [Step(action="click", ref="e2")],
            _lines(page),
            (_START, _AFTER),
            (),
            frozenset(),
        ),
    )
    assert len(browser.site_trail.last("thr_2736", 30)) == 1
    tool: RegisteredTool = _tool("browser_action_save")
    prepared: PreparedCall = await tool.prepare(
        {"name": "pay", "description": "Pays a bill", "batches": 1, "params": {}}, _ctx(browser, tmp_path)
    )
    with pytest.raises(ToolInputError, match="longer than the 200 characters"):
        await prepared.run(_ctx(browser, tmp_path))
    assert not list(site_actions_dir().rglob("v*.json"))


def test_replay_pure_helpers_check_fix_roles_tab_paths_and_untrusted_results() -> None:
    lines: tuple[SnapshotLine, ...] = _lines(_ROWS + '\n    - link "Elsewhere" [ref=e20]')
    whole: PeekedLines = PeekedLines(url=_START, lines=lines, partial=False)
    partial: PeekedLines = PeekedLines(url=_START, lines=lines, partial=True)
    entry: TrailEntry = trail_entry(
        [Step(action="click", ref="e13"), Step(action="press", key="Enter")],
        lines,
        (_START, _AFTER),
        (),
        frozenset(),
    )
    action: SiteAction = action_of([entry], _draft("open-row"), 1)
    batch = action.batches[0]

    assert _fix_locator(batch, whole, None) is None
    fixed_loc = _fix_locator(batch, whole, _Fix(0, "e14"))
    assert isinstance(fixed_loc, Locator) and fixed_loc.role == "button"
    for bad_peek, bad_fix, role in (
        (partial, _Fix(0, "e14"), "button"),
        (whole, _Fix(0, "e20"), "button"),
        (whole, _Fix(0, "e99"), "button"),
        (whole, _Fix(1, "e14"), "none"),
    ):
        refused = _fix_locator(batch, bad_peek, bad_fix)
        assert isinstance(refused, ToolResult) and refused.is_error
        assert f"acts on ({role})" in refused.text

    assert _moved_text("http://127.0.0.1:8123/rows/done?ok=1", "/rows/done", "ok") is None
    assert _moved_text("", "/", "ok") is None
    assert _moved_text("http://127.0.0.1:8123/login", "/rows/done", "act out") == (
        "the tab is at /login, not /rows/done as the batch leaves it.\n\nact out"
    )

    unhealed: ToolResult = _unhealed_result(action, 0, "weighed as destructive", "act out")
    assert unhealed.is_error and unhealed.untrusted
    assert "stopped after batch 1: weighed as destructive" in unhealed.text
    assert unhealed.text.endswith("\n\nact out")

    next_version: SiteAction = healed(action, 0, 0, fixed_loc, (), "run_2", 2.0)
    done: ToolResult = _replayed_result(action, 0, 1.5, next_version, "final page")
    assert not done.is_error and done.untrusted
    assert "batches 1 to 1 went through in 1.5 s." in done.text
    assert "version 2 now" in done.text and "version 1 is kept" in done.text
    assert done.text.endswith("\n\nfinal page")


_ONE: StepTally = StepTally(verified=1, contradicted=0, uncertain=0, not_checked=0, failed=0)
_SHRUNK: str = _ROWS.replace('    - button "Open" [ref=e14]', "")
_UNLOGGED: str = "the audit log could not be written"


class _Answers(_Nested):
    """Nested calls whose ``browser_act`` comes back as given."""

    def __init__(self, is_error: bool, refused: bool, flags: tuple[str, ...]) -> None:
        super().__init__(_ONE)
        self._is_error: bool = is_error
        self._refused: bool = refused
        self._flags: tuple[str, ...] = flags

    async def call(self, name: str, arguments: JsonObject) -> NestedResult:
        answered: NestedResult = await super().call(name, arguments)
        if name != "browser_act":
            return answered
        return replace(answered, is_error=self._is_error, refused=self._refused, flags=self._flags)


async def _call(tool: str, arguments: JsonObject, ctx: ToolContext) -> ToolResult:
    prepared: PreparedCall = await _tool(tool).prepare(arguments, ctx)
    return await prepared.run(ctx)


def _in_place(name: str, steps: list[Step]) -> None:
    """An action whose batch leaves the tab where it was, so that a replay of it can go through."""
    entry: TrailEntry = trail_entry(steps, _lines(_ROWS), (_START, _START), (), frozenset())
    write_next(site_actions_dir(), action_of([entry], _draft(name), 1))


def _break_audit(name: str) -> None:
    """A folder where the audit log belongs: ``append_audit`` raises ``OSError``."""
    (site_actions_dir() / "127.0.0.1" / name / "audit.jsonl").mkdir(parents=True)


def _versions(name: str) -> list[str]:
    return sorted(path.name for path in (site_actions_dir() / "127.0.0.1" / name).glob("v*.json"))


def _resume_of(result: ToolResult) -> str:
    found: re.Match[str] | None = re.search(r'resume "([^"]+)"', result.text)
    assert found is not None, result.text
    return found.group(1)


async def test_a_save_whose_audit_line_cannot_be_written_is_still_a_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3712: the version is on disk before its audit line, so the save says so, once."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    _break_audit("open-row")
    browser: _Browser = _Browser(_START, _lines(_ROWS))
    browser.site_trail.note(
        "thr_2736",
        trail_entry([Step(action="click", ref="e13")], _lines(_ROWS), (_START, _START), (), frozenset()),
    )
    saved: ToolResult = await _call(
        "browser_action_save",
        {"name": "open-row", "description": "Opens a row", "batches": 1, "params": {}},
        _ctx(browser, tmp_path),
    )
    assert not saved.is_error and "Saved the site action" in saved.text
    assert _UNLOGGED in saved.text
    assert _versions("open-row") == ["v1.json"]


@pytest.mark.parametrize(
    ("nested", "page", "steps", "is_error", "refused", "said"),
    [
        (_Answers(False, False, ()), _ROWS, 1, False, False, "Replayed"),
        (_Answers(True, True, ()), _ROWS, 1, True, True, "was refused"),
        (_Answers(True, False, ()), _ROWS, 1, True, False, "failed at batch 1"),
        (_Answers(False, False, ()), "- main:", 1, False, False, "is NOT done"),
        (_Answers(False, False, ()), _ROWS, 2, True, False, "was not started"),
    ],
)
async def test_a_replay_whose_audit_line_cannot_be_written_keeps_its_outcome(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    nested: _Answers,
    page: str,
    steps: int,
    is_error: bool,
    refused: bool,
    said: str,
) -> None:
    """Item 3712: ran, refused, failed, missed and over the cap each stay what they are."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    _in_place("open-row", [Step(action="click", ref="e13")] * steps)
    _break_audit("open-row")
    ctx: ToolContext = _ctx(_Browser(_START, _lines(page)), tmp_path, nested=nested, cap=1)
    result: ToolResult = await _call("browser_action_run", {"site": "127.0.0.1", "name": "open-row"}, ctx)
    assert (result.is_error, result.refused) == (is_error, refused)
    assert said in result.text
    assert result.text.count(_UNLOGGED) == 1


@pytest.mark.parametrize(
    ("flags", "is_error", "said", "versions"),
    [
        ((), False, "is version 2 now", ["v1.json", "v2.json"]),
        (("destructive",), True, "stopped after batch 1", ["v1.json"]),
    ],
)
async def test_a_heal_whose_audit_line_cannot_be_written_keeps_its_outcome(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    flags: tuple[str, ...],
    is_error: bool,
    said: str,
    versions: list[str],
) -> None:
    """Item 3712: the resume the miss gave works, and the healed or unhealed replay says what it came to."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    _in_place("open-second", [Step(action="click", ref="e14")])
    _break_audit("open-second")
    ctx: ToolContext = _ctx(_Browser(_START, _lines(_SHRUNK)), tmp_path, nested=_Answers(False, False, flags))
    start: JsonObject = {"site": "127.0.0.1", "name": "open-second"}
    token: str = _resume_of(await _call("browser_action_run", start, ctx))
    result: ToolResult = await _call("browser_action_run", {**start, "resume": token, "fix": "e13"}, ctx)
    assert result.is_error == is_error
    assert said in result.text
    assert result.text.count(_UNLOGGED) == 1
    assert _versions("open-second") == versions


async def test_a_resume_outlives_every_call_that_sends_nothing_and_is_used_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3712: another site or name, a moved tab and a fix of no such element leave the resume; of two right calls
    at once, one sends the batch."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    _in_place("open-second", [Step(action="click", ref="e14")])
    nested: _Nested = _Nested(_ONE)
    browser: _Browser = _Browser(_START, _lines(_SHRUNK))
    ctx: ToolContext = _ctx(browser, tmp_path, nested=nested)
    start: JsonObject = {"site": "127.0.0.1", "name": "open-second"}
    token: str = _resume_of(await _call("browser_action_run", start, ctx))
    nested.calls.clear()
    right: JsonObject = {**start, "resume": token, "fix": "e13"}
    for wrong, url, said in (
        ({**right, "site": "localhost"}, _START, "that resume is of 127.0.0.1/open-second"),
        ({**right, "name": "open-first"}, _START, "that resume is of 127.0.0.1/open-second"),
        (right, _AFTER, "the tab is not where the replay stopped"),
        ({**right, "fix": "e99"}, _START, "is not an element of the role"),
    ):
        browser._url = url
        refused: ToolResult = await _call("browser_action_run", wrong, ctx)
        assert refused.is_error and said in refused.text, refused.text
    assert nested.calls == []
    browser._url = _START
    both: list[ToolResult] = await asyncio.gather(
        _call("browser_action_run", right, ctx), _call("browser_action_run", right, ctx)
    )
    assert sorted(result.is_error for result in both) == [False, True]
    assert [name for name, _ in nested.calls] == ["browser_act"]


async def test_a_resume_taken_while_its_page_is_read_again_leaves_no_new_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3712: a resumed replay that misses another step after another call claimed the resume keeps none, which
    would send the batch a second time."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    _in_place("open-both", [Step(action="click", ref="e14"), Step(action="click", ref="e13")])
    browser: _Browser = _Browser(_START, _lines('- main:\n  - button "Else" [ref=e1]'))
    start: JsonObject = {"site": "127.0.0.1", "name": "open-both"}
    ctx: ToolContext = _ctx(browser, tmp_path, nested=_Nested())
    token: str = _resume_of(await _call("browser_action_run", start, ctx))

    class _Claimed(_Nested):
        async def call(self, name: str, arguments: JsonObject) -> NestedResult:
            held = browser.site_trail.held_resume("thr_2736", token)
            assert held is not None and browser.site_trail.claim_resume("thr_2736", held)
            return await super().call(name, arguments)

    browser._lines = _lines(_SHRUNK)
    nested: _Claimed = _Claimed()
    result: ToolResult = await _call(
        "browser_action_run", {**start, "resume": token, "fix": "e13"}, _ctx(browser, tmp_path, nested=nested)
    )
    assert result.is_error and "was used" in result.text, result.text
    assert [name for name, _ in nested.calls] == ["browser_snapshot"]
