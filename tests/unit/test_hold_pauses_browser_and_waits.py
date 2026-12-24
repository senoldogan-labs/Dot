"""Item 3773: while the phone holds the Mac, no browser tool changes a page and no wait's command runs."""

import asyncio
import inspect
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import MagicMock

import pytest
from tests.unit.test_desktop_remote_hold import READY, SCOPE, _enabled, _hold

from dotagent.browser.session import BrowserSession
from dotagent.config import load_default_config
from dotagent.core.errors import ToolExecutionError
from dotagent.desktop.remote_hold import DesktopInputPaused, HoldRefused, Lease, RemoteHold
from dotagent.policy.sandbox import NO_SEAL, UNSANDBOXED, SwitchedSandbox
from dotagent.tools import owned_shell
from dotagent.tools.browser import build_browser_tools
from dotagent.tools.browser_actions import build_browser_action_tools
from dotagent.tools.context import ToolContext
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
