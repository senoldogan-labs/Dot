"""Item 3550: optional native focus restoration only, with an inert driver and application adapter."""

import asyncio
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock

import pytest
from tests.unit.test_browser_channels import _Context, _Driver
from tests.unit.test_desktop_remote_hold import _enabled, _hold, _started

from dotagent.browser import session as browser
from dotagent.browser import window
from dotagent.browser.pool import BrowserPool
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import load_default_config
from dotagent.desktop import call_stop
from dotagent.desktop.remote_hold import HoldRefused, Lease, RemoteHold
from dotagent.desktop.types import AppInfo
from dotagent.phone.ports import DEFAULT_PHONE_PORTS

_APP = AppInfo(21, "Fixture app", "fixture.app", "/fixture.app", "regular", True)
_CHROME = 42


@pytest.fixture
def focus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[RemoteHold, Mock]:
    hold = _hold()
    _enabled(hold)
    post = Mock()
    monkeypatch.setattr(
        "dotagent.desktop.apps",
        SimpleNamespace(frontmost_pid=lambda: _CHROME, list_apps=lambda: [_APP], activate=post),
        raising=False,
    )
    monkeypatch.setattr(window, "_taken", lambda *_: True)
    monkeypatch.setattr(browser, "focused_app", lambda: _APP)
    monkeypatch.setattr(browser, "front_pid", lambda: _APP.pid)
    monkeypatch.setattr(browser, "chrome_to_watch", lambda _: _CHROME)
    monkeypatch.setattr("dotagent.browser.pool.browser_data_dir", lambda *_: tmp_path)
    return hold, post


def _start(hold: RemoteHold) -> Lease:
    return _started(hold, now=time.time())


def _drop(hold: RemoteHold) -> None:
    assert hold.lease is not None
    hold.end("phone-a", hold.lease.hold_id, time.time(), "drop")


async def test_a_hold_asked_for_during_a_visible_start_waits_for_it_and_no_focus_is_restored(
    tmp_path: Path, focus: tuple[RemoteHold, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start's window would open under the owner's hand (item 3773), so the hold is given once it is over. The phone
    has asked by then, so the focus is left where it is."""
    hold, post = focus
    app = load_default_config()
    config = app.browser.model_copy(update={"headless": False, "mode": "own", "raise_window": False})
    session = BrowserSession(config, app.server, DEFAULT_PHONE_PORTS, tmp_path, tmp_path, no_runs_at_work)
    session._owner_hold = hold
    driver = _Driver(__file__)
    context = _Context()
    monkeypatch.setattr(window, "_taken", lambda *_: pytest.fail("stale startup must not wait on native focus"))

    async def launch(**_options: Any) -> _Context:
        with pytest.raises(HoldRefused, match="finishing"):
            _start(hold)
        return context

    driver.chromium.launch_persistent_context = launch
    session._playwright = cast(Any, driver)
    try:
        assert await session._ensure_context() is context
        assert session._context is context
        post.assert_not_called()
    finally:
        await session.aclose()


async def test_both_pool_modes_share_arbiter_and_old_popup_is_not_replayed(
    tmp_path: Path, focus: tuple[RemoteHold, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    hold, post = focus
    app = load_default_config()
    config = app.browser.model_copy(update={"headless": False, "mode": "attach", "raise_window": False})
    pool = BrowserPool(config, app.server, DEFAULT_PHONE_PORTS, tmp_path, no_runs_at_work, owner_hold=hold)
    main, own = pool.main, pool.session_for("own")
    assert main._owner_hold is own._owner_hold is hold
    own._chrome_pid = _CHROME
    reached_opener, continue_opener = asyncio.Event(), asyncio.Event()
    opener_page = cast(Any, SimpleNamespace(url="about:blank"))
    opener_tab = browser.Tab(page=opener_page)
    own._threads["fixture"] = browser.ThreadTabs()
    own._threads["fixture"].tabs.append(opener_tab)
    register = AsyncMock()
    monkeypatch.setattr(own, "_guard_quietly", AsyncMock())
    monkeypatch.setattr(own, "_register", register)

    async def opener() -> Any:
        reached_opener.set()
        await continue_opener.wait()
        return opener_page

    page = cast(Any, SimpleNamespace(opener=opener, is_closed=lambda: True, url="about:blank"))
    await own._note_front()
    own._on_page(page)
    async with asyncio.timeout(2):
        await reached_opener.wait()
        _start(hold)
        await own._note_front()
        assert own._front_before is None
        _drop(hold)
        await own._note_front()
        continue_opener.set()
        await asyncio.gather(*own._adopting)
        await asyncio.gather(*own._front_returns)
    register.assert_awaited_once()
    post.assert_not_called()
    own._return_front(own._front_before)
    await asyncio.gather(*own._front_returns)
    post.assert_called_once_with(_APP, window._RETURN_S)


@pytest.mark.parametrize("cancel", [True, False])
async def test_owned_focus_worker_stops_before_a_fresh_activation_stage(
    focus: tuple[RemoteHold, Mock], cancel: bool
) -> None:
    hold, post = focus
    loop = asyncio.get_running_loop()
    stage_entered, exited = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    sent: list[str] = []

    def activate(*_args: object) -> None:
        try:
            loop.call_soon_threadsafe(stage_entered.set)
            assert release.wait(2)
            call_stop.check_call_stop()
            sent.append("second stage")
        finally:
            loop.call_soon_threadsafe(exited.set)

    post.side_effect = activate
    permit = window.focus_permit(hold)
    assert permit is not None
    job = asyncio.create_task(window.run_focus(lambda stop: window.return_front(_APP.pid, _CHROME, permit, stop)))
    async with asyncio.timeout(3):
        try:
            await stage_entered.wait()
            if cancel:
                job.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await job
            else:
                with pytest.raises(HoldRefused, match="finishing"):
                    _start(hold)
        finally:
            release.set()
        await exited.wait()
        if not cancel:
            await job
    assert sent == []


def test_focus_does_not_override_another_app_after_poll(
    focus: tuple[RemoteHold, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    hold, post = focus
    permit = window.focus_permit(hold)
    assert permit is not None
    monkeypatch.setattr("dotagent.desktop.apps.frontmost_pid", lambda: 700)
    window.give_focus_back(_APP, _CHROME, permit, call_stop.WorkerStop())
    post.assert_not_called()


@pytest.mark.skipif(sys.platform != "darwin", reason="open_runtime uses the macOS kernel path checks")
async def test_runtime_shares_owner_control_across_desktop_and_both_browser_modes() -> None:
    from dotagent.evals.runner import eval_config, eval_environment, scratch_home
    from dotagent.runtime import close_runtime, open_runtime

    with scratch_home() as home, eval_environment(home, {}):
        runtime = await open_runtime(eval_config(load_default_config()), {})
        try:
            pool = runtime.browsers
            assert pool.session_for("own")._owner_hold is runtime.desktop.remote_hold
            assert pool.session_for("attach")._owner_hold is runtime.desktop.remote_hold
        finally:
            await close_runtime(runtime)


def test_control_changed_during_the_real_focus_poll_skips_activation(monkeypatch: pytest.MonkeyPatch) -> None:
    # _taken runs; only the platform source of the foreground change is a fixture.
    hold = _hold()
    _enabled(hold)
    post = Mock()

    def foreground() -> int:
        _start(hold)
        return _CHROME

    monkeypatch.setattr(
        "dotagent.desktop.apps", SimpleNamespace(frontmost_pid=foreground, activate=post), raising=False
    )
    permit = window.focus_permit(hold)
    assert permit is not None
    window.give_focus_back(_APP, _CHROME, permit, call_stop.WorkerStop())
    post.assert_not_called()
