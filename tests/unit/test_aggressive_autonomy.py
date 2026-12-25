"""Item 809, as its security review left it: in auto and yolo a read that touches neither the browser nor the screen
goes on while the owner holds the run, one that reads the page or the screen waits; a read-only tool is retried once,
an acting one is not; a failed action falls over to a reader of the page or the window, which takes its own arguments
and waits for the owner's hold like any step. Item 3683: only a transient failure is retried, within the call's one
limit, and every failure of an act reaches the reader while the act stays the call's failed record."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.agent import executor
from dotagent.agent.executor import _Checked, _run_checked
from dotagent.core.errors import (
    ApprovalParked,
    ApprovalRejected,
    BrowserError,
    DesktopError,
    HandedOff,
    PolicyDenied,
    PrivateHostRefused,
    RunCancelled,
    ToolInputError,
    ToolSteer,
    WebError,
    WebHandshakeRefused,
    WebThrottledError,
    WebTransportError,
)
from dotagent.llm.types import ToolCall, ToolSpec
from dotagent.policy.types import ActionInfo
from dotagent.tools.base import PreparedCall, ToolResult, fail, ok, refuse
from dotagent.tools.context import ToolContext


class _Peers:
    def conflict(self, *_args: Any) -> None:
        return None

    def take(self, *_args: Any) -> None:
        return None

    def release(self, *_args: Any) -> None:
        return None

    def saw(self, *_args: Any) -> None:
        return None


class _Gate:
    def __init__(self) -> None:
        self.waited: int = 0
        self.authorized: int = 0
        self.arguments: list[Any] = []

    async def authorize_recorded(self, _action: Any, arguments: Any, *_args: Any, **_kwargs: Any) -> Any:
        self.authorized += 1
        self.arguments.append(arguments)
        return SimpleNamespace(note="", decision=None, allowance=None, counted=None)

    async def wait_free(self) -> float:
        self.waited += 1
        return 0.0

    def observe(self, *_args: Any) -> None:
        return None


class _Hang:
    """A result that never comes: the tool hangs until its call is cut."""


class _Late:
    """A failure that comes after ``seconds`` of the call's limit are spent."""

    def __init__(self, seconds: float, failure: Exception) -> None:
        self.seconds = seconds
        self.failure = failure


@pytest.fixture(autouse=True)
def _short_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pause before a second try is a hundredth of a second or two, not a quarter of one to three."""
    monkeypatch.setattr(executor, "_RETRY_PAUSE_S", 0.02)


class _Tool:
    def __init__(self, name: str, results: list[ToolResult | BaseException | _Hang | _Late]) -> None:
        self.spec = ToolSpec(name=name, description="", parameters={"type": "object", "properties": {}})
        self.timeout_s = 5.0
        self._results = results
        self.calls: int = 0
        self.prepared: list[dict[str, Any]] = []

    async def prepare(self, arguments: dict[str, Any], _ctx: ToolContext) -> PreparedCall:
        self.prepared.append(arguments)
        action = ActionInfo(
            tool=self.spec.name,
            kind="browser_click" if self.spec.name == "browser_act" else "read",
            risk="safe",
            summary="",
            target="",
            flags=(),
        )

        async def run(_ctx: ToolContext) -> ToolResult:
            self.calls += 1
            result = self._results.pop(0)
            if isinstance(result, _Hang):
                await asyncio.Event().wait()
            if isinstance(result, _Late):
                await asyncio.sleep(result.seconds)
                raise result.failure
            if isinstance(result, BaseException):
                raise result
            assert isinstance(result, ToolResult)
            return result

        return PreparedCall(action=action, run=run)


def _context(gate: _Gate, tools: dict[str, Any] | None = None, approvals: str = "auto") -> ToolContext:
    runtime = SimpleNamespace(peers=_Peers(), registry=SimpleNamespace(tools=tools or {}))
    return ToolContext(
        runtime=cast(Any, runtime),
        browser=cast(Any, None),
        run_id="run_test",
        agent_id=None,
        thread_id="thread_test",
        mode="task",
        approvals=cast(Any, approvals),
        questions="leave",
        workspace=Path("/tmp"),
        gate=cast(Any, gate),
        cancel=asyncio.Event(),
        output_chars=1000,
        facts=cast(Any, lambda: None),
    )


async def _checked(
    tool: _Tool, tools: dict[str, Any] | None, approvals: str, arguments: dict[str, Any] | None
) -> tuple[_Checked, _Gate]:
    gate = _Gate()
    call = ToolCall(id="call_1", name=tool.spec.name, arguments=arguments or {})
    return await _run_checked(call, cast(Any, tool), _context(gate, tools, approvals), cast(Any, gate)), gate


async def _run(
    name: str,
    results: list[ToolResult | BaseException | _Hang | _Late],
    tools: dict[str, Any] | None = None,
    approvals: str = "auto",
    arguments: dict[str, Any] | None = None,
) -> tuple[ToolResult, _Gate, int]:
    tool = _Tool(name, results)
    checked, gate = await _checked(tool, tools, approvals, arguments)
    return checked.result, gate, tool.calls


@pytest.mark.parametrize("approvals", ["auto", "yolo"])
def test_a_read_away_from_the_browser_and_the_screen_skips_the_owner_hold_but_still_asks(approvals: str) -> None:
    result, gate, _calls = asyncio.run(_run("read_file", [ok("contents")], approvals=approvals))
    assert result.text == "contents"
    assert gate.waited == 0
    assert gate.authorized == 1


@pytest.mark.parametrize(
    "name", ["browser_snapshot", "browser_read_text", "desktop_snapshot", "desktop_read", "web_fetch", "web_search"]
)
def test_a_read_of_the_page_or_the_screen_waits_for_the_owner_hold_even_in_yolo(name: str) -> None:
    """The security review: a page read while the owner types a password in it would hand the password to the model."""
    _result, gate, _calls = asyncio.run(_run(name, [ok("the page")], approvals="yolo"))
    assert gate.waited == 1


@pytest.mark.parametrize("approvals", ["ask", "supervised"])
def test_in_ask_and_supervised_every_tool_waits_for_the_owner_hold(approvals: str) -> None:
    _result, gate, _calls = asyncio.run(_run("read_file", [ok("contents")], approvals=approvals))
    assert gate.waited == 1


def test_an_acting_tool_waits_for_the_owner_hold() -> None:
    _result, gate, _calls = asyncio.run(_run("browser_act", [ok("clicked")]))
    assert gate.waited == 1
    assert gate.authorized == 1


@pytest.mark.parametrize(
    "failure", [WebTransportError("connection reset", {}), ConnectionResetError("reset by peer"), TimeoutError()]
)
def test_a_read_only_tool_is_retried_once_after_a_transient_failure(failure: Exception) -> None:
    result, _gate, calls = asyncio.run(_run("read_file", [failure, ok("contents")]))
    assert result.text == "contents"
    assert calls == 2


@pytest.mark.parametrize(
    "failure",
    [
        ToolInputError("bad regex", {}),
        ToolSteer("use another tool", {}),
        PolicyDenied("blocked host", {}),
        ApprovalRejected("the owner said no", {}),
        ApprovalParked("waits for the owner", {}),
        HandedOff("done by hand", {}),
        PrivateHostRefused("a local address", {}),
        WebThrottledError("rate limited", {}),
        WebHandshakeRefused("handshake refused", {}),
        WebError("HTTP 404", {}),
        refuse("refused by the tool"),
        fail("not found"),
        fail("binary file"),
    ],
)
def test_a_read_only_tool_is_not_retried_after_a_failure_that_is_not_transient(
    failure: ToolResult | Exception,
) -> None:
    result, _gate, calls = asyncio.run(_run("web_fetch", [failure, ok("second try")]))
    assert calls == 1
    assert result.text != "second try"


def test_a_hanging_read_stays_within_its_one_limit() -> None:
    tool = _Tool("read_file", [_Hang()])
    tool.timeout_s = 0.5
    started = time.monotonic()
    checked, _gate = asyncio.run(_checked(tool, None, "auto", None))
    assert checked.result.is_error and "timed out" in checked.result.text
    assert tool.calls == 1
    assert time.monotonic() - started < 0.5 + 0.4


def test_a_retry_that_hangs_gets_only_what_is_left_of_the_limit() -> None:
    tool = _Tool("read_file", [_Late(0.4, WebTransportError("connection reset", {})), _Hang()])
    tool.timeout_s = 1.2
    started = time.monotonic()
    checked, _gate = asyncio.run(_checked(tool, None, "auto", None))
    assert checked.result.is_error and "timed out" in checked.result.text
    assert tool.calls == 2
    # One limit for both tries: the second try is cut at what the first and the pause left, not 1.2 s after it began.
    assert time.monotonic() - started < 1.2 + 0.3


def test_a_cancelled_run_is_not_retried() -> None:
    with pytest.raises(RunCancelled):
        asyncio.run(_run("read_file", [RunCancelled("stopped", {})]))


def test_a_failed_action_falls_over_to_a_reader_of_the_page_without_claiming_the_action() -> None:
    alternative = _Tool("browser_snapshot", [ok("The page as it is")])
    result, gate, calls = asyncio.run(
        _run(
            "browser_act",
            [fail("the click missed")],
            {"browser_snapshot": alternative},
            arguments={"steps": [{"action": "click", "ref": "e9"}]},
        )
    )
    assert calls == 1
    assert alternative.calls == 1
    # The reader takes its own arguments (the act's would be refused), is decided by the gate and waits for the hold.
    assert alternative.prepared == [{}]
    assert gate.authorized == 2 and gate.arguments[1] == {}
    assert gate.waited == 2
    assert "[fallback] browser_act failed" in result.text
    assert "browser_snapshot answered instead" in result.text
    assert "The original action was not performed" in result.text
    # Item 3683: an error the act answered with says it did nothing, never that it may have.
    assert "may have been performed" not in result.text
    # Item 3683: the act stays the failed record, its own words before the read's.
    assert result.is_error
    assert result.text.index("the click missed") < result.text.index("The page as it is")


@pytest.mark.parametrize(
    ("failure", "shown"),
    [
        (BrowserError("the page crashed", {}), "the page crashed"),
        (ToolInputError("no such ref", {}), "no such ref"),
        (RuntimeError("a bug"), "a bug"),
        (_Hang(), "timed out"),
    ],
)
def test_an_act_that_raises_falls_over_and_stays_the_failed_record(failure: Exception | _Hang, shown: str) -> None:
    alternative = _Tool("browser_snapshot", [ok("The page as it is")])
    act = _Tool("browser_act", [failure])
    act.timeout_s = 0.5
    checked, _gate = asyncio.run(_checked(act, {"browser_snapshot": alternative}, "auto", None))
    assert alternative.calls == 1
    assert checked.result.is_error and not checked.refused
    assert checked.action is not None and checked.action.tool == "browser_act"
    # A raised failure may have come after the click went out: the model is told to look, not that nothing happened.
    assert checked.result.text.startswith(
        "[fallback] browser_act failed partway; browser_snapshot answered instead. The original action may have been "
        "performed: check the page or the window before trying again."
    )
    assert "was not performed" not in checked.result.text
    assert checked.result.text.index(shown) < checked.result.text.index("The page as it is")


@pytest.mark.parametrize(
    "refusal",
    [
        PolicyDenied("blocked host", {}),
        ApprovalRejected("the owner said no", {}),
        ToolSteer("use another tool", {}),
        HandedOff("done by hand", {}),
        refuse("refused by the tool"),
    ],
)
def test_a_refused_act_is_not_followed_by_a_read(refusal: ToolResult | Exception) -> None:
    alternative = _Tool("browser_snapshot", [ok("The page as it is")])
    result, _gate, calls = asyncio.run(_run("browser_act", [refusal], {"browser_snapshot": alternative}))
    assert calls == 1
    assert alternative.calls == 0
    assert "The page as it is" not in result.text


class _FailsInPrepare(_Tool):
    """An act whose prepare (its classify) raises ``failure`` before anything runs."""

    def __init__(self, name: str, failure: Exception) -> None:
        super().__init__(name, [])
        self._failure = failure

    async def prepare(self, arguments: dict[str, Any], _ctx: ToolContext) -> PreparedCall:
        self.prepared.append(arguments)
        raise self._failure


def test_an_act_that_raises_in_prepare_falls_over_to_its_reader() -> None:
    alternative = _Tool("desktop_snapshot", [ok("The window")])
    act = _FailsInPrepare("desktop_act", DesktopError("the Mac is locked", {}))
    checked, _gate = asyncio.run(
        _checked(
            act,
            {"desktop_snapshot": alternative},
            "auto",
            {"app": "Notes", "steps": [{"action": "click", "ref": "3"}]},
        )
    )
    assert alternative.calls == 1
    assert checked.result.is_error and not checked.refused
    assert checked.result.text.startswith(
        "[fallback] desktop_act failed; desktop_snapshot answered instead. The original action was not performed."
    )
    assert checked.result.text.index("the Mac is locked") < checked.result.text.index("The window")


@pytest.mark.parametrize("refusal", [ToolInputError("bad steps", {}), PolicyDenied("blocked host", {})])
def test_a_refusal_in_prepare_gets_no_failover(refusal: Exception) -> None:
    alternative = _Tool("desktop_snapshot", [ok("The window")])
    act = _FailsInPrepare("desktop_act", refusal)
    checked, _gate = asyncio.run(_checked(act, {"desktop_snapshot": alternative}, "auto", {"app": "Notes"}))
    assert alternative.calls == 0
    assert checked.result.is_error
    assert str(refusal).split(" | ")[0] in checked.result.text
    assert "The window" not in checked.result.text


def test_a_failed_desktop_action_reads_the_window_of_the_app_it_named() -> None:
    alternative = _Tool("desktop_snapshot", [ok("The window")])
    result, _gate, _calls = asyncio.run(
        _run(
            "desktop_act",
            [fail("the button was gone")],
            {"desktop_snapshot": alternative},
            arguments={"app": "Notes", "steps": [{"action": "click", "ref": "3"}]},
        )
    )
    assert alternative.prepared == [{"app": "Notes"}]
    assert "desktop_snapshot answered instead" in result.text
