"""Item 3773: while the phone holds the Mac, no browser tool changes a page and no wait's command runs."""

import asyncio
import inspect
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from structlog.testing import capture_logs
from tests.unit.test_desktop_remote_hold import READY, SCOPE, _enabled, _hold

from dotagent.browser.session import BrowserSession
from dotagent.config import load_default_config
from dotagent.core.errors import StoreError, ToolExecutionError
from dotagent.core.types import JsonObject
from dotagent.desktop.remote_hold import DesktopInputPaused, HoldRefused, Lease, RemoteHold
from dotagent.llm.types import ToolSpec
from dotagent.policy.sandbox import NO_SEAL, UNSANDBOXED, SwitchedSandbox
from dotagent.policy.types import ActionInfo
from dotagent.store.models import CountedStep
from dotagent.tools import owned_shell
from dotagent.tools.base import PreparedCall, RegisteredTool, ToolResult, ok
from dotagent.tools.browser import build_browser_tools
from dotagent.tools.browser_actions import build_browser_action_tools
from dotagent.tools.context import ToolContext
from dotagent.tools.desktop_hold import planned_input
from dotagent.tools.wait_ends import WaitEnds
from dotagent.tools.waits import build_wait_tools

# The browser tools that change no page. Written out here: a tool added to the product's own list must be added here
# too, by someone who has asked whether it changes a page.
_READS: frozenset[str] = frozenset(
    {
        "browser_action_save",
        "browser_console",
        "browser_extract",
        "browser_find",
        "browser_links",
        "browser_logins",
        "browser_read_text",
        "browser_requests",
        "browser_screenshot",
        "browser_snapshot",
        "browser_wait_text",
    }
)
# The session's methods that only read a page, and the two the owner calls for themselves.
_UNPAUSED: frozenset[str] = frozenset(
    {
        "_acting",
        "_scripting",
        "_view_once_gone_on",  # waits and reads, as snapshot does (item 4071)
        "background_calls",
        "call_answer",
        "clean_for_owner",
        "console_messages",
        "extract",
        "find",
        "links",
        "read_text",
        "screenshot",
        "snapshot",
        "wait_text",
    }
)


def _phone(hold: RemoteHold) -> Callable[[], Lease]:
    """The phone's one signed request to hold the Mac: each call sends it again, as the app does after a busy reply."""
    _enabled(hold)
    challenge = hold.challenge("phone-a", SCOPE, time.time())
    proof: str = f"sig:phone-a:{challenge.message('phone-a').decode()}"
    return lambda: hold.start("phone-a", challenge.hold_id, SCOPE, proof, READY, time.time())


def _drop(hold: RemoteHold) -> None:
    assert hold.lease is not None
    hold.end("phone-a", hold.lease.hold_id, time.time(), "drop")


async def test_every_browser_tool_that_is_not_a_read_is_refused_during_a_hold() -> None:
    hold = _hold()
    _phone(hold)()
    runtime = SimpleNamespace(desktop=SimpleNamespace(remote_hold=hold))
    ctx = cast(ToolContext, MagicMock(runtime=runtime, browser=MagicMock(current_url=lambda _: "")))
    tools = {tool.spec.name: tool for tool in (*build_browser_tools(), *build_browser_action_tools())}
    assert tools.keys() >= _READS
    # The window of a human check opens at the owner's word, for their hand (item 4080).
    for name in tools.keys() - _READS - {"browser_handoff"}:
        with pytest.raises(DesktopInputPaused):
            await tools[name].prepare({}, ctx)
    for name in ("browser_snapshot", "browser_screenshot"):
        await tools[name].prepare({}, ctx)


def test_only_reads_and_the_owners_own_calls_skip_the_acting_lock() -> None:
    skipping: set[str] = {
        name
        for name, method in inspect.getmembers(BrowserSession, inspect.isfunction)
        if "self._locked(" in inspect.getsource(method)
    }
    assert skipping == _UNPAUSED


def test_a_call_that_waits_for_an_answer_holds_nobody_up_and_does_not_go_on_after_a_hold() -> None:
    hold = _hold()
    take = _phone(hold)
    with hold.admit(hold.ticket()):
        with hold.set_aside():
            pass
        with pytest.raises(HoldRefused, match="finishing"):  # admitted again after the answer
            take()
        with pytest.raises(DesktopInputPaused), hold.set_aside():
            raise AssertionError("no question is asked once a hold waits")
    take()
    _drop(hold)
    again = _phone(hold)
    with pytest.raises(DesktopInputPaused), hold.admit(hold.ticket()), hold.set_aside():
        again()
        _drop(hold)
    assert _phone(hold)() is hold.lease


def test_what_a_rule_does_to_a_page_is_waited_for_and_refused_only_during_a_hold() -> None:
    hold = _hold()
    take = _phone(hold)
    with hold.unless_held():
        with pytest.raises(HoldRefused, match="finishing"):
            take()
        with hold.unless_held():  # a hold that waits refuses it nothing
            pass
    take()
    with pytest.raises(DesktopInputPaused), hold.unless_held():
        raise AssertionError("it ran under the owner's hand")


async def test_a_task_that_outlives_a_planned_call_is_not_bound_to_it() -> None:
    hold = _hold()
    finished = asyncio.Event()

    async def outlives() -> int:
        await finished.wait()
        return hold.ticket()

    with hold.plan(hold.ticket()):
        later: asyncio.Task[int] = asyncio.create_task(outlives())
    _phone(hold)()
    _drop(hold)
    finished.set()
    assert await later == hold.ticket()


_ON_A_MAC = pytest.mark.skipif(sys.platform != "darwin", reason="a wait's command is judged by macOS's paths")


def _wait_context(hold: RemoteHold, workspace: Path) -> ToolContext:
    return cast(
        ToolContext,
        SimpleNamespace(
            runtime=SimpleNamespace(
                desktop=SimpleNamespace(remote_hold=hold),
                config=load_default_config(),
                shell_env={"PATH": "/usr/bin:/bin"},
                protected=(),
                dot_paths=(),
                sandbox=SwitchedSandbox(UNSANDBOXED, NO_SEAL, False, False, paths_open=UNSANDBOXED),
                approvals=SimpleNamespace(free=False),
                waits=WaitEnds(),
            ),
            workspace=workspace,
            approvals="yolo",
            unattended=False,
            run_id="run",
            owner_words=None,
        ),
    )


@pytest.fixture
def receipts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[], int]]:
    """How many commands the restart fence would find at work: the journal's receipts, written on every platform."""
    home: Path = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DOT_HOME", str(home))
    owner = owned_shell.journal.Owner(7000, 10.25, b"a" * 16)
    monkeypatch.setattr(owned_shell.journal, "_owner", lambda: owner)
    yield lambda: len(list(home.glob(".managed-shell-v1-*")))


async def _until(true: Callable[[], bool]) -> None:
    for _ in range(500):
        if true():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("it did not come within 10 s")


@_ON_A_MAC
async def test_a_waits_command_is_stopped_by_a_hold_and_asked_again_after_it(
    tmp_path: Path, receipts: Callable[[], int]
) -> None:
    hold = _hold()
    take = _phone(hold)
    ctx = _wait_context(hold, tmp_path)
    built: Path = tmp_path / "built"
    command: str = f"until test -f {built}; do sleep 0.1; done"
    call = await build_wait_tools()[0].prepare({"command": command, "every_s": 2, "within_minutes": 1}, ctx)
    waiting = asyncio.create_task(call.run(ctx))
    await _until(lambda: receipts() == 1)
    with pytest.raises(HoldRefused, match="finishing"):
        take()
    await _until(lambda: receipts() == 0)  # the command's group is gone
    take()
    await asyncio.to_thread(built.touch)
    await asyncio.sleep(2.5)  # past the next check's turn
    assert not waiting.done() and receipts() == 0
    _drop(hold)
    result = await waiting
    assert not result.is_error and "exit 0" in result.text


@_ON_A_MAC
async def test_a_wait_begun_during_a_hold_starts_no_command_until_it_ends(
    tmp_path: Path, receipts: Callable[[], int]
) -> None:
    hold = _hold()
    _phone(hold)()
    ctx = _wait_context(hold, tmp_path)
    await asyncio.to_thread((tmp_path / "built").touch)
    call = await build_wait_tools()[0].prepare(
        {"command": f"test -f {tmp_path / 'built'}", "every_s": 2, "within_minutes": 1}, ctx
    )
    waiting = asyncio.create_task(call.run(ctx))
    await asyncio.sleep(0.5)
    assert not waiting.done() and receipts() == 0
    _drop(hold)
    assert "exit 0" in (await waiting).text


@_ON_A_MAC
async def test_a_wait_whose_command_cannot_be_confirmed_gone_starts_no_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[object] = []

    async def stuck(*args: object) -> tuple[int | None, owned_shell.Ending]:
        started.append(args)
        return None, owned_shell.Ending.STOP_UNCONFIRMED

    monkeypatch.setattr("dotagent.tools.waits.managed_command", stuck)
    ctx = _wait_context(_hold(), tmp_path)
    call = await build_wait_tools()[0].prepare({"command": "test -f built", "every_s": 2, "within_minutes": 1}, ctx)
    with pytest.raises(ToolExecutionError, match="not confirmed gone"):
        await call.run(ctx)
    assert len(started) == 1


class _CountingStore:
    """The store's one door this file watches: what a refused call takes back of what the gate counted."""

    def __init__(self) -> None:
        self.taken_back: list[CountedStep] = []

    async def uncount_step(self, counted: CountedStep) -> None:
        self.taken_back.append(counted)


async def _prepared(
    hold: RemoteHold,
    counted: CountedStep | None,
    inner: Callable[[ToolContext], object],
) -> tuple[PreparedCall, ToolContext, list[CountedStep]]:
    """A desktop call prepared under ``hold``, with what the gate counted for it, ready to run."""
    store = _CountingStore()
    ctx = cast(
        ToolContext,
        SimpleNamespace(
            runtime=SimpleNamespace(desktop=SimpleNamespace(remote_hold=hold), store=store),
            counted=counted,
        ),
    )

    async def prepare(raw: JsonObject, context: ToolContext) -> PreparedCall:
        async def run(run_context: ToolContext) -> ToolResult:
            result = inner(run_context)
            assert isinstance(result, ToolResult)
            return result

        return PreparedCall(
            action=ActionInfo(tool="desktop_act", kind="read", risk="safe", summary="act", target="", flags=()),
            run=run,
        )

    tool = RegisteredTool(
        spec=ToolSpec(name="desktop_act", description="Act.", parameters={"type": "object", "properties": {}}),
        modes=frozenset({"task"}),
        parallel_safe=False,
        timeout_s=5.0,
        prepare=prepare,
    )
    return await planned_input(tool).prepare({}, ctx), ctx, store.taken_back


def _pace(spend_row: int | None, pace_row: int | None) -> CountedStep:
    return CountedStep(run_id="run", ts=10.25, spend_row=spend_row, pace_row=pace_row)


async def test_a_call_refused_at_the_hold_takes_its_pace_back() -> None:
    # Item 4142: prepared before the owner took the Mac and gave it back, the call never starts, so the pace the
    # gate counted for it must not stay counted against the run.
    hold = _hold()
    ran: list[str] = []
    counted = _pace(spend_row=None, pace_row=7)
    call, ctx, taken_back = await _prepared(hold, counted, lambda context: ran.append("ran") or ok("ran"))
    take = _phone(hold)
    take()
    _drop(hold)
    with pytest.raises(DesktopInputPaused):
        await call.run(ctx)
    assert ran == []
    assert taken_back == [counted]


async def test_the_same_refused_call_takes_its_pace_back_only_once() -> None:
    hold = _hold()
    counted = _pace(spend_row=None, pace_row=7)
    call, ctx, taken_back = await _prepared(hold, counted, lambda context: ok("ran"))
    take = _phone(hold)
    take()
    _drop(hold)
    for _ in range(2):
        with pytest.raises(DesktopInputPaused):
            await call.run(ctx)
    assert taken_back == [counted]


async def test_a_pause_inside_the_call_keeps_its_pace_counted() -> None:
    # Once the call has started, something may have gone out: a pause from inside takes nothing back.
    hold = _hold()
    counted = _pace(spend_row=None, pace_row=7)

    def refuse(context: ToolContext) -> ToolResult:
        raise DesktopInputPaused()

    call, ctx, taken_back = await _prepared(hold, counted, refuse)
    with pytest.raises(DesktopInputPaused):
        await call.run(ctx)
    assert taken_back == []


async def test_a_refused_call_never_takes_a_payment_back() -> None:
    # The pace goes back; the spend the gate counted stays counted, so this path can never uncount a payment.
    hold = _hold()
    counted = _pace(spend_row=3, pace_row=7)
    call, ctx, taken_back = await _prepared(hold, counted, lambda context: ok("ran"))
    take = _phone(hold)
    take()
    _drop(hold)
    with pytest.raises(DesktopInputPaused):
        await call.run(ctx)
    assert taken_back == [counted.model_copy(update={"spend_row": None})]
    assert taken_back[0].spend_row is None and taken_back[0].pace_row == 7


@pytest.mark.parametrize("counted", [_pace(spend_row=3, pace_row=None), None], ids=["spend-only", "uncounted"])
async def test_a_refused_call_with_no_pace_counted_takes_nothing_back(counted: CountedStep | None) -> None:
    hold = _hold()
    call, ctx, taken_back = await _prepared(hold, counted, lambda context: ok("ran"))
    take = _phone(hold)
    take()
    _drop(hold)
    with pytest.raises(DesktopInputPaused):
        await call.run(ctx)
    assert taken_back == []


async def test_a_store_that_does_not_take_the_pace_back_leaves_the_refusal_as_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hold = _hold()
    call, ctx, _ = await _prepared(hold, _pace(spend_row=3, pace_row=7), lambda _: pytest.fail("the refused call ran"))
    refusal = DesktopInputPaused("before the call")
    monkeypatch.setattr(hold, "plan", MagicMock(side_effect=refusal))
    locked = StoreError("the database stayed locked by another process", {})
    monkeypatch.setattr(ctx.runtime.store, "uncount_step", AsyncMock(side_effect=locked))
    with capture_logs() as logs, pytest.raises(DesktopInputPaused) as told:
        await call.run(ctx)
    assert told.value is refusal
    assert [(entry["event"], entry["pace_row"]) for entry in logs] == [("desktop_refused_pace_kept", 7)]
