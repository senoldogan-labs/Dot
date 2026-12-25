"""A desktop step never holds a run for minutes unseen (items 2222, 2221 and 2220): the look after a batch
has a deadline of its own, an AppleScript's keys through System Events are Dot's own input rather than the owner's
return, and the wait for the owner to step away is short. Fakes stand in for accessibility, the events and macOS's
clock of the last input, so nothing reaches the screen."""

import threading
import time
from pathlib import Path

import pytest

from dotagent.config import DesktopConfig, load_default_config
from dotagent.core.outcomes import StepReport
from dotagent.desktop import actions, ax, session
from dotagent.desktop.actions import Effect, Inspection, StepEnv
from dotagent.desktop.presence import OwnerPresence
from dotagent.desktop.safety import StepContext
from dotagent.desktop.session import DesktopSession, StepReview, closing_timeout_note, no_browser_chrome
from dotagent.desktop.types import ActOutcome, AppInfo, DisplayInfo, Rect, Snapshot, Step
from dotagent.tools.apple import posts_input

_CHROME: AppInfo = AppInfo(
    pid=900, name="Google Chrome", bundle_id="com.google.Chrome", bundle_path="", kind="regular", frontmost=True
)
_AWAY_S: float = 600.0
# The deadline the tests give the look after a batch, and how long a fake that hangs holds the worker thread.
_DEADLINE_S: float = 0.3
# The hung look sleeps this long. The batch's bound is the deadline (0.3 s); the assert leaves a busy loop most of this
# sleep to fire the deadline late and still fails if the batch waits for the look to finish.
_HANG_S: float = 4.0


class _Mac:
    """macOS's clock of the last input, and the time."""

    def __init__(self) -> None:
        self.now: float = 10_000.0
        self.last_input: float = 0.0

    def idle(self) -> float:
        return self.now - self.last_input

    def clock(self) -> float:
        return self.now

    def touch(self) -> None:
        self.last_input = self.now

    def presence(self) -> OwnerPresence:
        return OwnerPresence(self.idle, self.clock, _AWAY_S)


def _env(tmp_path: Path) -> StepEnv:
    return StepEnv(
        app=_CHROME,
        app_element="app-element",
        elements={},
        running=(_CHROME,),
        displays=(DisplayInfo(display_id=1, bounds=Rect(0, 0, 2000, 1200), main=True),),
        scale=1.0,
        source=object(),
        config=load_default_config().desktop,
        failsafe_file=tmp_path / "STOP",
        expected_front=_CHROME.pid,
        expected_pointer=None,
        preferred=frozenset(),
        secure_field=lambda inspection, what: None,
        owner_here=False,
    )


def _session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DesktopSession:
    """A session on fakes whose steps go at once (nobody at the Mac); the look after the batch is the test's."""
    monkeypatch.setattr(session.apps, "ensure_window_server", lambda: None)
    monkeypatch.setattr(DesktopSession, "_prepare_acting", lambda self: None)
    monkeypatch.setattr(session, "_needs_front", lambda steps, nodes: False)
    monkeypatch.setattr(session, "CLOSING_DEADLINE_S", _DEADLINE_S)

    def open_env(self: DesktopSession, state: object, name: object, steps: object, secure_field: object) -> StepEnv:
        return _env(tmp_path)

    monkeypatch.setattr(DesktopSession, "_open_env", open_env)
    monkeypatch.setattr(
        actions,
        "inspect_step",
        lambda env, step, lines: Inspection(
            target="the account row",
            context=StepContext(role="other", app="Google Chrome", element=None, secure=False, line=None),
        ),
    )
    monkeypatch.setattr(actions, "execute_step", lambda env, step, reviewed: Effect("done", None, False, None))
    config: DesktopConfig = load_default_config().desktop.model_copy(
        update={"show_pointer": False, "give_front_back": False}
    )
    return DesktopSession(config, tmp_path / "STOP", no_browser_chrome, None, None)


async def _allow(review: StepReview) -> None:
    return None


class _Hung:
    """A read of a window that does not answer, on the desktop's one worker thread, for ``_HANG_S`` or until the test
    lets it go: what is behind it then need not be waited for."""

    def __init__(self) -> None:
        self._gone: threading.Event = threading.Event()

    def read(self) -> None:
        self._gone.wait(_HANG_S)

    def let_go(self) -> None:
        self._gone.set()


async def _click(held: DesktopSession) -> tuple[ActOutcome, float]:
    began: float = time.monotonic()
    outcome: ActOutcome = await held.act(
        "thread", None, [Step(action="click", x=773.0, y=409.0)], _allow, lambda inspection, what: None, 1000
    )
    return outcome, time.monotonic() - began


def _assert_sent_and_unread(outcome: ActOutcome, took: float) -> None:
    # A second before the hung look would let go: the result came from the deadline, not from the look ending.
    assert took < _HANG_S - 1.0, f"the batch took {took:.1f} s, its look's deadline being {_DEADLINE_S} s"
    reports: tuple[StepReport, ...] = outcome.steps
    assert [(report.outcome, report.dispatched) for report in reports] == [("done", "sent")]
    assert outcome.view is None
    assert outcome.view_note == closing_timeout_note(_DEADLINE_S)
    assert "desktop_snapshot" in (outcome.view_note or "")


async def test_a_window_that_never_settles_does_not_hold_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held: DesktopSession = _session(tmp_path, monkeypatch)
    hung: _Hung = _Hung()
    monkeypatch.setattr(ax, "wait_until_quiet", lambda pid, quiet_s, max_s: hung.read())
    try:
        outcome, took = await _click(held)
        _assert_sent_and_unread(outcome, took)
    finally:
        hung.let_go()
        await held.close()


async def test_a_read_of_the_window_that_blocks_does_not_hold_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held: DesktopSession = _session(tmp_path, monkeypatch)
    hung: _Hung = _Hung()
    monkeypatch.setattr(ax, "wait_until_quiet", lambda pid, quiet_s, max_s: None)

    async def blocked_look(self: DesktopSession, state: object, app: object, request: object) -> object:
        return await self._call(hung.read)

    monkeypatch.setattr(DesktopSession, "_look", blocked_look)
    try:
        outcome, took = await _click(held)
        _assert_sent_and_unread(outcome, took)
    finally:
        hung.let_go()
        await held.close()


async def test_a_read_that_blocks_while_chrome_wakes_its_accessibility_does_not_hold_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pre-push review's case: Chrome shows almost nothing to accessibility, the look asks it to wake, and a read
    of that wake does not answer. The rest it owes is queued behind the read, not awaited, so the deadline holds."""
    held: DesktopSession = _session(tmp_path, monkeypatch)
    monkeypatch.setattr(ax, "wait_until_quiet", lambda pid, quiet_s, max_s: None)
    monkeypatch.setattr(ax, "app_element", lambda pid, timeout_s: "app-element")
    monkeypatch.setattr(ax, "wake_accessibility", lambda element: None)
    rested: list[object] = []
    monkeypatch.setattr(ax, "rest_accessibility", rested.append)
    monkeypatch.setattr(session, "_WAKE_POLL_S", 0.01)
    hung: _Hung = _Hung()
    reads: list[int] = []

    def walk(*args: object) -> session._Walk:
        reads.append(len(reads))
        if len(reads) > 1:
            hung.read()  # the read during the wake does not answer
        bare = Snapshot(pid=_CHROME.pid, nodes=(), elements={}, next_ref=1, truncated=False, elapsed_ms=0.0, skipped={})
        return session._Walk(snapshot=bare, windows=(), scale=1.0)

    monkeypatch.setattr(session, "_walk_job", walk)
    try:
        outcome, took = await _click(held)
        _assert_sent_and_unread(outcome, took)
        assert len(reads) == 2 and rested == [], "the rest waits behind the read that does not answer"
    finally:
        hung.let_go()
        await held.close()
    assert rested == ["app-element"], "the rest the wake owed ran once the read let go"


async def test_an_applescripts_keys_are_dots_own_and_not_the_owners_return(tmp_path: Path) -> None:
    """The run of 2026-11-30: ⌘V sent through System Events reset macOS's clock, and the next desktop_act waited two
    minutes for the owner to step away from input that was Dot's."""
    mac: _Mac = _Mac()
    config: DesktopConfig = load_default_config().desktop
    held: DesktopSession = DesktopSession(config, tmp_path / "STOP", no_browser_chrome, None, mac.presence())
    presence_read: OwnerPresence = mac.presence()

    async def script_presses_keys() -> str:
        mac.now += 0.4
        mac.touch()  # what System Events' keystroke does to macOS's clock
        mac.now += 0.2
        return "pasted"

    try:
        mac.now += _AWAY_S
        assert held._presence is not None and held._presence.away()
        assert await held.own_input(script_presses_keys()) == "pasted"
        mac.now += 5
        assert held._presence.away(), "Dot's own keys read as the owner's return"
        # The same keys, not noted, read as the owner at the Mac: what the step after the script used to wait on.
        assert not presence_read.away()
        # The owner's own touch after the script is still seen.
        mac.touch()
        assert not held._presence.away()
    finally:
        await held.close()


def test_which_scripts_post_input() -> None:
    assert posts_input('tell application "System Events" to keystroke "v" using command down')
    assert posts_input('Application("System Events").keystroke("v")')
    assert posts_input('tell application "System Events" to key code 36')
    assert posts_input('tell application "System Events" to click button "OK" of window 1 of process "Dot"')
    assert not posts_input('tell application "Google Chrome" to get URL of active tab of window 1')
    # A script that only reads through System Events posts nothing: its span must not hide the owner's touch.
    assert not posts_input('tell application "System Events" to get name of every process whose frontmost is true')
    assert not posts_input('tell application "Notes" to make new note with properties {body:"click here"}')
    assert not posts_input('tell application "System Events" to display dialog "click OK"')


def test_the_wait_for_the_owner_to_step_away_is_short() -> None:
    # A step that waits for the owner to step away holds the run at most two minutes (it was four hours).
    assert load_default_config().desktop.away_wait_s <= 120


def test_quiet_window_slices_stop_at_silence_or_the_settle_deadline() -> None:
    assert ax._quiet_slice(now=10.1, last=10.0, quiet_s=0.5, deadline=12.0) == pytest.approx(0.4)
    assert ax._quiet_slice(now=11.8, last=11.6, quiet_s=0.5, deadline=12.0) == pytest.approx(0.2)
    assert ax._quiet_slice(now=10.5, last=10.0, quiet_s=0.5, deadline=12.0) == pytest.approx(0.0)
    assert ax._quiet_slice(now=12.1, last=12.0, quiet_s=0.5, deadline=12.0) < 0.0
    assert ax._remaining_sleep_s(now=9.7, deadline=10.0) == pytest.approx(0.3)
    assert ax._remaining_sleep_s(now=10.4, deadline=10.0) == 0.0
