"""Item 3705: a look at the page that fails after a batch's steps ran is told beside their results, never in their
place, and an upload copies no more than its limits and leaves no copy when it fails or is stopped."""

import asyncio
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.browser import session
from dotagent.browser.render import render_act_outcome
from dotagent.browser.session import BrowserSession
from dotagent.browser.types import PAGE_UNCHANGED, ActOutcome, PageView, ScriptRun, TextView
from dotagent.config import load_default_config
from dotagent.core.errors import BrowserError, DotError, ForbiddenUrlError, ToolExecutionError, ToolInputError
from dotagent.core.outcomes import OutcomeCheck, StepOutcome, StepReport, page_reacted
from dotagent.core.types import JsonObject
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.tools import browser as browser_tools
from dotagent.tools.base import PreparedCall, RegisteredTool, ToolResult
from dotagent.tools.context import ToolContext

_URL: str = "https://example.com/order"


def _view() -> PageView:
    return PageView(
        url=_URL,
        title="Order",
        tab_index=0,
        tabs=(),
        status=200,
        mode="full",
        body='- button "Cancel" [ref=e2]',
        notes=(),
        offscreen_refs=0,
        overlay="",
        overlays=0,
    )


class _Browser:
    """A page whose one click goes through and changes nothing, and whose later looks fail as the test says."""

    def __init__(self, failing: str, failure: BaseException) -> None:
        self.failing: str = failing
        self.failure: BaseException = failure
        self.given: list[str] = []

    def _look(self, name: str) -> None:
        if name == self.failing:
            raise self.failure

    def current_url(self, thread_id: str) -> str:
        return _URL

    def held_back(self, thread_id: str, text: str) -> str:
        return text

    def holds_back(self, thread_id: str) -> bool:
        return False

    def mask_held(self, thread_id: str, error: DotError) -> None:
        return None

    def peek_lines(self, thread_id: str) -> None:
        return None

    def peek_line(self, thread_id: str, ref: str) -> str:
        return '- button "Cancel" [ref=e2]'

    def peek_near(self, thread_id: str, ref: str) -> tuple[str, ...]:
        return ()

    async def act(self, *args: object) -> ActOutcome:
        report: StepReport = StepReport(
            index=1, description="click e2", outcome="done", detail=PAGE_UNCHANGED, dispatched="sent"
        )
        return ActOutcome(steps=(report,), stopped=None, view=_view())

    async def press_again(self, *args: object) -> ScriptRun:
        return ScriptRun(end="value", text="true", url=_URL, surprise=None, seconds=0.1)

    async def snapshot(self, thread_id: str, hide_secrets: bool) -> PageView:
        self._look("snapshot")
        return _view()

    async def read_text(self, thread_id: str, ref: str | None, offset: int, max_chars: int) -> TextView:
        self._look("read_text")
        return TextView(url=_URL, text="Thank you", offset=0, total_chars=9)

    async def upload(self, thread_id: str, ref: str, paths: list[str], hide_secrets: bool) -> PageView:
        self.given = list(paths)
        self._look("upload")
        return _view()


def _context(browser: _Browser, workspace: Path) -> ToolContext:
    async def judge_click(facts: object, run_id: str) -> object:
        return SimpleNamespace(reasons=(), note="")

    async def judge_page(facts: object, run_id: str) -> None:
        browser._look("judge")

    runtime: Any = SimpleNamespace(
        config=load_default_config(),
        approvals=SimpleNamespace(free=False),
        judge=SimpleNamespace(judge_click=judge_click, judge_page=judge_page),
        desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)),
        protected=(),
        dot_paths=(),
    )
    return ToolContext(
        runtime=runtime,
        browser=cast(Any, browser),
        run_id="run_kept",
        agent_id=None,
        thread_id="thr_kept",
        mode="task",
        approvals="yolo",
        questions="leave",
        workspace=workspace,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=20_000,
        facts=cast(Any, lambda: None),
    )


async def _call(name: str, arguments: JsonObject, ctx: ToolContext) -> ToolResult:
    tool: RegisteredTool = next(tool for tool in browser_tools.build_browser_tools() if tool.spec.name == name)
    prepared: PreparedCall = await tool.prepare(arguments, ctx)
    return await prepared.run(ctx)


_ACT: JsonObject = {"steps": [{"action": "click", "ref": "e2"}], "expect": "a thank you"}


@pytest.mark.parametrize(
    ("failing", "failure", "said"),
    [
        ("snapshot", BrowserError("the page closed", {}), "the page closed"),
        ("read_text", BrowserError("reading the page failed", {}), "reading the page failed"),
        ("judge", RuntimeError("no answer"), "RuntimeError"),
    ],
)
async def test_a_look_that_fails_after_the_steps_keeps_their_results(
    tmp_path: Path, failing: str, failure: Exception, said: str
) -> None:
    result: ToolResult = await _call("browser_act", _ACT, _context(_Browser(failing, failure), tmp_path))
    assert not result.is_error and result.tally is not None
    assert "Steps: 1 done" in result.text and "1. click e2" in result.text
    assert f"failed ({said})" in result.text and "do not repeat the ones that are done" in result.text
    # The second click of the retry is told though the page was not read after it.
    assert "retried with a script on e2" in result.text


@pytest.mark.parametrize("failing", ["snapshot", "read_text"])
async def test_an_address_the_rules_refuse_after_the_steps_names_them(tmp_path: Path, failing: str) -> None:
    refused: ForbiddenUrlError = ForbiddenUrlError("the page may not be opened", _URL, "blocked", "document")
    with pytest.raises(ForbiddenUrlError, match="these steps went through: step 1 click e2"):
        await _call("browser_act", _ACT, _context(_Browser(failing, refused), tmp_path))


@pytest.mark.parametrize("failing", ["snapshot", "read_text", "judge"])
async def test_a_cancel_during_a_look_stays_a_cancel(tmp_path: Path, failing: str) -> None:
    with pytest.raises(asyncio.CancelledError):
        await _call("browser_act", _ACT, _context(_Browser(failing, asyncio.CancelledError()), tmp_path))


def _copies(home: Path) -> list[Path]:
    root: Path = home / "uploads"
    return sorted(root.iterdir()) if root.is_dir() else []


def _files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, contents: tuple[str, ...]) -> JsonObject:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    for number, text in enumerate(contents):
        (tmp_path / f"{number}.txt").write_text(text, encoding="utf-8")
    return {"ref": "e2", "paths": [f"{number}.txt" for number in range(len(contents))]}


def _text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _copy_begun(home: Path) -> bool:
    return any(home.glob("uploads/*/0/0.txt"))


async def _until(condition: Callable[[], bool]) -> None:
    for _ in range(1000):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("what the test waits for did not happen")


@pytest.mark.macos
@pytest.mark.parametrize(
    ("contents", "said"),
    [(("12345678901",), "0.txt is over the limit"), (("123456", "123456"), "over the limit of 0 MB together")],
)
async def test_files_over_a_limit_are_refused_before_any_is_copied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, contents: tuple[str, ...], said: str
) -> None:
    monkeypatch.setattr(browser_tools, "_UPLOAD_FILE_BYTES", 10, raising=False)
    monkeypatch.setattr(browser_tools, "_UPLOAD_TOTAL_BYTES", 10, raising=False)
    arguments: JsonObject = _files(tmp_path, monkeypatch, contents)
    browser: _Browser = _Browser("", BrowserError("unused", {}))
    with pytest.raises(ToolInputError, match=said):
        await _call("browser_upload", arguments, _context(browser, tmp_path))
    assert browser.given == [] and _copies(tmp_path / "home") == []


@pytest.mark.macos
async def test_a_failure_on_the_second_file_leaves_no_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arguments: JsonObject = _files(tmp_path, monkeypatch, ("one", "two"))
    opened: Callable[[int, str], int] = browser_tools.open_regular

    def unreadable_second(folder: int, name: str) -> int:
        if name == "1.txt":
            return os.open(tmp_path / name, os.O_WRONLY)
        return opened(folder, name)

    monkeypatch.setattr(browser_tools, "open_regular", unreadable_second)
    with pytest.raises(ToolExecutionError, match="not uploaded"):
        await _call("browser_upload", arguments, _context(_Browser("", BrowserError("unused", {})), tmp_path))
    assert _copies(tmp_path / "home") == []


@pytest.mark.macos
@pytest.mark.parametrize("failure", [BrowserError("no file field", {}), asyncio.CancelledError()])
async def test_an_upload_that_fails_or_is_stopped_leaves_no_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: BaseException
) -> None:
    arguments: JsonObject = _files(tmp_path, monkeypatch, ("one",))
    browser: _Browser = _Browser("upload", failure)
    with pytest.raises(type(failure)):
        await _call("browser_upload", arguments, _context(browser, tmp_path))
    assert browser.given != [] and _copies(tmp_path / "home") == []


@pytest.mark.macos
async def test_copies_the_page_holds_are_kept_when_the_look_after_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arguments: JsonObject = _files(tmp_path, monkeypatch, ("one",))
    browser: _Browser = _Browser("upload", BrowserError("the upload went through", {"files_given": 1}))
    with pytest.raises(BrowserError):
        await _call("browser_upload", arguments, _context(browser, tmp_path))
    assert _text(browser.given[0]) == "one"


async def test_an_error_after_the_page_was_given_the_files_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    async def given(*args: object) -> None:
        return None

    async def unread(*args: object) -> PageView:
        raise BrowserError("the page closed", {})

    @asynccontextmanager
    async def acting(*args: object, **options: object) -> Any:
        yield SimpleNamespace()

    async def current(thread: object) -> object:
        return SimpleNamespace(expect_chooser=False, page=None)

    async def nothing(*args: object) -> None:
        return None

    monkeypatch.setattr(session, "upload_files", given)
    fake: Any = SimpleNamespace(
        _acting=acting,
        _current_tab=current,
        _enforce_landing=nothing,
        _settle_acted=nothing,
        _changes_view=unread,
        _config=SimpleNamespace(action_timeout_s=1.0),
    )
    with pytest.raises(BrowserError, match="the upload went through") as raised:
        await BrowserSession.upload(fake, "thr", "e2", ["/tmp/one"], True)
    assert raised.value.context["files_given"] == 1


@pytest.mark.macos
async def test_a_cancel_while_a_file_is_copied_leaves_no_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arguments: JsonObject = _files(tmp_path, monkeypatch, ("one",))
    reading, writing = os.pipe()
    monkeypatch.setattr(browser_tools, "open_regular", lambda folder, name: reading)
    ctx: ToolContext = _context(_Browser("", BrowserError("unused", {})), tmp_path)
    call: asyncio.Task[ToolResult] = asyncio.create_task(_call("browser_upload", arguments, ctx))
    await _until(lambda: _copy_begun(tmp_path / "home"))
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call
    os.write(writing, b"late")
    os.close(writing)
    await _until(lambda: not _copies(tmp_path / "home"))


def _step(index: int, outcome: StepOutcome, *checks: OutcomeCheck) -> StepReport:
    return StepReport(index=index, description="click e2", outcome=outcome, detail="", dispatched="sent", checks=checks)


_SLOW: OutcomeCheck = OutcomeCheck(condition="the page shows Sent", status="uncertain", evidence="", reason="not yet")


@pytest.mark.parametrize(
    ("steps", "told"),
    [
        ((_step(1, "done", page_reacted("its content")),), True),
        ((_step(1, "done", page_reacted("its content")), _step(2, "done", page_reacted("its address"))), True),
        ((_step(1, "done", page_reacted("its content"), _SLOW),), False),
        ((_step(1, "done"),), False),
        ((_step(1, "done", page_reacted("its content")), _step(2, "failed")), False),
        ((), False),
    ],
)
def test_an_act_whose_steps_were_all_seen_to_do_something_says_where_to_look(
    steps: tuple[StepReport, ...], told: bool
) -> None:
    """Item 4092: such an act was followed by a picture of the page its own answer had just shown."""
    header: str = render_act_outcome(ActOutcome(steps=steps, stopped=None, view=_view()), "n0nce", 4_000).split("\n")[0]
    assert ("what changed is below" in header) is told, header
