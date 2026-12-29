"""A Cloudflare challenge is known, pressed with a pointer that travels to it, and left to the owner on a card when it
does not pass; once they are ready, a plain window opens for them (items 4071 and 4080)."""

import asyncio
import math
import random
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from structlog.testing import capture_logs
from tests.unit.test_desktop_remote_hold import _hold
from tests.unit.test_hold_pauses_browser_and_waits import _drop, _phone

from dotagent.agent import gate as gate_module
from dotagent.agent.attachments import RunInbox, UserInput
from dotagent.agent.gate import RunGate
from dotagent.agent.human_checks import (
    READY_TTL_S,
    CheckToPass,
    LeftCheck,
    check_args,
    check_digest,
    check_of,
    left_check_text,
)
from dotagent.agent.verify import new_facts
from dotagent.browser import handoff, pointer
from dotagent.browser import session as browser
from dotagent.browser.challenge import challenge_answer, challenge_frame, challenge_title
from dotagent.browser.render import render_page_view
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import HandoffOutcome, HumanCheckOutcome, PageView
from dotagent.config import load_default_config
from dotagent.connections.web import chrome_time
from dotagent.core.errors import BrowserError
from dotagent.core.paths import browser_incognito_dir
from dotagent.core.types import JsonObject
from dotagent.desktop.remote_hold import DesktopInputPaused, RemoteHold
from dotagent.policy.types import ActionInfo
from dotagent.tools import browser as tools
from dotagent.tools.base import RegisteredTool, ToolResult
from dotagent.tools.context import ToolContext

_URL: str = "https://shop.example/users/sign_in"
_THREAD: str = "thread-1"
# The title of the challenge page as Dot's browser showed it.
_CHALLENGE: str = "Just a moment..."
_PASSED: handoff.WindowEnd = handoff.WindowEnd(True, "the page opened past its check", False)


def _unwritten() -> bool:
    """The owner wrote nothing in the chat."""
    return False


def _view(challenge: bool = False, url: str = _URL) -> PageView:
    return PageView(
        tab_index=1,
        url=url,
        title="Just a moment..." if challenge else "Sign in",
        status=403 if challenge else 200,
        mode="full",
        body="- main",
        overlay="",
        overlays=0,
        offscreen_refs=0,
        tabs=(),
        notes=(),
        challenge=challenge,
    )


@pytest.mark.parametrize(
    ("status", "mitigated", "expected"),
    [(403, "challenge", True), (503, "challenge", True), (403, None, False), (200, "challenge", False)],
)
def test_a_challenge_answer_is_a_403_or_503_that_says_so(status: int, mitigated: str | None, expected: bool) -> None:
    assert challenge_answer(status, mitigated) is expected


@pytest.mark.parametrize(
    "title",
    [
        "Just a moment...",
        "Performing security verification",
        "Verify you are human",
        "Bir dakika lütfen...",
    ],
)
def test_a_challenge_is_known_by_its_title(title: str) -> None:
    assert challenge_title(title)


def test_an_ordinary_title_is_no_challenge() -> None:
    assert not challenge_title("HackerOne sign in")
    assert not challenge_title("")


def test_only_cloudflares_challenge_host_is_a_challenge_frame() -> None:
    assert challenge_frame("https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/g/turnstile/x")
    assert not challenge_frame("https://challenges.cloudflare.com.example/turnstile")
    assert not challenge_frame("https://shop.example/?u=https://challenges.cloudflare.com/")
    assert not challenge_frame("about:blank")


def test_a_challenge_page_says_so_in_the_views_header() -> None:
    assert "a challenge page" in render_page_view(_view(challenge=True), "n", 1_000)
    assert "a challenge page" not in render_page_view(_view(), "n", 1_000)


class _Mouse:
    def __init__(self) -> None:
        self.moves: list[tuple[float, float]] = []
        self.clicks: list[tuple[float, float, float]] = []
        self.events: list[str] = []

    async def move(self, x: float, y: float) -> None:
        self.moves.append((x, y))
        self.events.append("move")

    async def click(self, x: float, y: float, delay: float) -> None:
        self.clicks.append((x, y, delay))
        self.events.append("click")

    async def down(self) -> None:
        self.events.append("down")

    async def up(self) -> None:
        self.events.append("up")


class _MousePage:
    """A page that is only its mouse; who watches a page is kept by the page itself, so it is no plain namespace."""

    def __init__(self, mouse: _Mouse) -> None:
        self.mouse = mouse


async def test_a_press_travels_to_its_pixel_over_eight_to_twelve_points(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pointer, "_BETWEEN_S", (0.0, 0.0))
    random.seed(4071)
    for _ in range(100):
        mouse = _Mouse()
        await pointer.press_at(cast(Any, _MousePage(mouse)), 200.0, 320.0)

        assert 8 <= len(mouse.moves) <= 12
        assert mouse.moves[-1] == (200.0, 320.0)
        assert mouse.clicks[0][:2] == (200.0, 320.0)
        assert mouse.clicks[0][2] > 0
        assert all(x >= 0 and y >= 0 for x, y in mouse.moves)
        # No single jump: the first point is nearer the start of the path than the pixel.
        assert math.dist(mouse.moves[0], (200.0, 320.0)) > 1.0


async def test_a_drag_holds_the_button_while_it_travels(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pointer, "_BETWEEN_S", (0.0, 0.0))
    mouse = _Mouse()

    await pointer.drag(cast(Any, _MousePage(mouse)), (50.0, 60.0), (250.0, 60.0))

    down: int = mouse.events.index("down")
    assert mouse.moves[down - 1] == (50.0, 60.0)
    assert mouse.events[-1] == "up"
    assert mouse.events[down + 1 : -1].count("move") >= 8
    assert mouse.moves[-1] == (250.0, 60.0)


def _database(path: Path, script: str, rows: list[tuple[str, tuple[object, ...]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(script)
        for statement, values in rows:
            connection.execute(statement, values)
        connection.commit()
    finally:
        connection.close()


def _cookie(profile: Path, host: str, written: float) -> None:
    moment: int = chrome_time(written)
    _database(
        profile / "Default/Network/Cookies",
        "CREATE TABLE cookies (host_key TEXT, name TEXT, creation_utc INTEGER, last_update_utc INTEGER);",
        [("INSERT INTO cookies VALUES (?, 'cf_clearance', ?, ?)", (host, moment, moment))],
    )


def _history(profile: Path, visits: list[tuple[str, str, float]]) -> None:
    rows: list[tuple[str, tuple[object, ...]]] = []
    for index, (url, title, at) in enumerate(visits):
        rows.append(("INSERT INTO urls VALUES (?, ?, ?)", (index, url, title)))
        rows.append(("INSERT INTO visits VALUES (?, ?)", (index, chrome_time(at))))
    _database(
        profile / "Default/History",
        "CREATE TABLE urls (id INTEGER, url TEXT, title TEXT); CREATE TABLE visits (url INTEGER, visit_time INTEGER);",
        rows,
    )


@pytest.mark.parametrize(
    ("title", "shown"),
    [("Just a moment...", "challenge"), ("Bir dakika lütfen...", "challenge"), ("Sign in", "page"), ("", "nothing")],
)
def test_the_title_of_the_sites_last_visit_says_what_stands_there(tmp_path: Path, title: str, shown: str) -> None:
    now: float = time.time()
    _history(tmp_path, [(_URL, title, now + 1)])

    assert handoff.window_shows(tmp_path, _URL, now, None) == shown


def test_a_visit_before_the_window_or_of_another_site_says_nothing(tmp_path: Path) -> None:
    now: float = time.time()
    _history(tmp_path, [(_URL, "Sign in", now - 3_600), ("https://other.example/", "Other", now + 1)])

    assert handoff.window_shows(tmp_path, _URL, now, None) == "nothing"


@pytest.mark.parametrize(
    ("host", "age", "shown"),
    [
        (".shop.example", -1, "clearance"),
        ("shop.example", -1, "clearance"),
        (".shop.example", 3_600, "nothing"),
        (".other.example", -1, "nothing"),
    ],
)
def test_a_clearance_cookie_written_for_the_site_since_the_window_opened_counts(
    tmp_path: Path, host: str, age: int, shown: str
) -> None:
    now: float = time.time()
    _cookie(tmp_path, host, now - age)

    assert handoff.window_shows(tmp_path, _URL, now, None) == shown


def _window(monkeypatch: pytest.MonkeyPatch, seen: list[str], *, quit_after: int | None = None) -> list[str]:
    """A window that shows ``seen`` read by read, its last read for good, and that the owner quits after
    ``quit_after`` reads; returns the reads made."""
    read: list[str] = []

    def shows(profile: Path, url: str, since: float, title: str | None) -> str:
        read.append(seen[min(len(read), len(seen) - 1)])
        return read[-1]

    def holder(profile: Path) -> int | None:
        return None if quit_after is not None and len(read) >= quit_after else 77

    monkeypatch.setattr(handoff, "window_shows", shows)
    monkeypatch.setattr(handoff, "profile_holder_pid", holder)
    monkeypatch.setattr(handoff, "_POLL_S", 0.01)
    return read


@pytest.mark.parametrize("seen", ["Just a moment...", None])
async def test_a_page_after_the_challenge_was_read_is_passed_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seen: str | None
) -> None:
    monkeypatch.setattr(handoff, "_SETTLE_S", 60.0)
    read = _window(monkeypatch, ["nothing", "challenge", "page"])

    ended = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0, seen, _unwritten)

    assert ended == handoff.WindowEnd(True, "the page opened past its check", False)
    assert read == ["nothing", "challenge", "page"]


async def test_a_title_with_no_challenge_before_it_must_stand_before_it_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first read can hold the title the address had at an earlier visit, before the window has written the
    challenge's: the owner is not to lose the window then."""
    monkeypatch.setattr(handoff, "_SETTLE_S", 0.2)
    _window(monkeypatch, ["page", "challenge"])

    ended = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 0.5, _CHALLENGE, _unwritten)

    assert (ended.passed, ended.timed_out) == (False, True)
    assert "not passed within" in ended.how


async def test_a_page_past_the_challenge_dot_saw_counts_once_it_has_stood(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(handoff, "_SETTLE_S", 0.1)
    read = _window(monkeypatch, ["page"])

    ended = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0, _CHALLENGE, _unwritten)

    assert ended.passed
    assert len(read) > 3


@pytest.mark.parametrize("shown", ["page", "clearance"])
async def test_a_page_with_its_check_inside_stays_open_until_the_owner_ends_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shown: str
) -> None:
    """Item 4080: the title of a page whose check is a box in a form is there from the start, and Cloudflare gives its
    clearance cookie for a page view alone too. Neither says anything of the check, so the window is not taken from the
    owner while they pass it."""
    monkeypatch.setattr(handoff, "_SETTLE_S", 0.05)
    _window(monkeypatch, [shown])
    ended = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 0.4, None, _unwritten)
    assert (ended.passed, ended.timed_out) == (False, True)

    _window(monkeypatch, [shown], quit_after=5)
    ended = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0, None, _unwritten)
    assert ended == handoff.WindowEnd(True, "the user closed the window", False)


@pytest.mark.parametrize(("shown", "passed"), [("page", True), ("nothing", True), ("challenge", False)])
async def test_a_message_of_the_owner_ends_the_wait_at_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shown: str, passed: bool
) -> None:
    monkeypatch.setattr(handoff, "_SETTLE_S", 60.0)
    read = _window(monkeypatch, [shown])

    ended = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0, None, lambda: len(read) >= 3)

    assert ended == handoff.WindowEnd(passed, "the user wrote in the chat", False)


async def test_a_window_the_owner_quits_is_judged_by_what_it_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(handoff, "_SETTLE_S", 60.0)
    _window(monkeypatch, ["challenge", "page"], quit_after=1)
    assert (await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0, _CHALLENGE, _unwritten)).passed

    _window(monkeypatch, ["challenge"], quit_after=1)
    ended = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0, _CHALLENGE, _unwritten)
    assert ended == handoff.WindowEnd(False, "the window was closed before the check was passed", False)


def _session(tmp_path: Path, **changes: object) -> BrowserSession:
    app = load_default_config()
    config = app.browser.model_copy(update={"mode": "own", **changes})
    return BrowserSession(config, app.server, tmp_path, tmp_path, no_runs_at_work)


async def test_the_window_has_the_profile_to_itself_and_dot_opens_the_page_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _session(tmp_path)
    steps: list[str] = []

    async def let_go() -> None:
        steps.append("chrome closed")

    async def open_window(profile: Path, url: str, channel: str) -> int:
        steps.append("window opened")
        return 77

    async def wait_passed(*_: object) -> handoff.WindowEnd:
        steps.append("waited")
        # Nothing may start Dot's Chrome on the profile the window holds.
        with pytest.raises(BrowserError, match="plain window"):
            await session._launch_own()
        return _PASSED

    async def close_window(profile: Path, pid: int) -> None:
        steps.append("window quit")

    async def open_url(thread_id: str, url: str, hide_secrets: bool) -> PageView:
        steps.append("page opened")
        return _view()

    async def tell() -> None:
        steps.append("owner told")

    monkeypatch.setattr(session, "_let_go", let_go)
    monkeypatch.setattr(session, "open_url", open_url)
    monkeypatch.setattr(browser, "open_window", open_window)
    monkeypatch.setattr(browser, "wait_passed", wait_passed)
    monkeypatch.setattr(browser, "close_window", close_window)

    outcome = await session.hand_off(_THREAD, _URL, 30.0, False, tell, None, _unwritten)

    assert outcome.passed
    assert steps == ["chrome closed", "window opened", "owner told", "waited", "window quit", "page opened"]
    session._require_not_handed_over()


async def test_a_challenge_dots_browser_passes_by_itself_after_the_window_is_waited_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _session(tmp_path)
    tab = SimpleNamespace(challenged=True)

    async def open_url(*_: object) -> PageView:
        asyncio.get_running_loop().call_later(0.05, setattr, tab, "challenged", False)
        return _view(challenge=True)

    @asynccontextmanager
    async def locked(thread_id: str) -> AsyncIterator[object]:
        yield SimpleNamespace()

    async def full_view(thread: object, shown: SimpleNamespace, hide_secrets: bool) -> PageView:
        return _view(challenge=shown.challenged)

    monkeypatch.setattr(session, "_let_go", AsyncMock())
    monkeypatch.setattr(session, "open_url", open_url)
    monkeypatch.setattr(session, "_locked", locked)
    monkeypatch.setattr(session, "_current_tab", AsyncMock(return_value=tab))
    monkeypatch.setattr(session, "_enforce_landing", AsyncMock())
    monkeypatch.setattr(session, "_full_view", full_view)
    monkeypatch.setattr(browser, "_CHALLENGE_GO_ON_POLL_S", 0.01)
    monkeypatch.setattr(browser, "open_window", AsyncMock(return_value=77))
    monkeypatch.setattr(browser, "wait_passed", AsyncMock(return_value=_PASSED))
    monkeypatch.setattr(browser, "close_window", AsyncMock())

    outcome = await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), None, _unwritten)

    assert outcome.passed
    assert not outcome.view.challenge


@pytest.mark.parametrize("stays", [False, True])
async def test_a_call_stopped_while_the_window_comes_up_quits_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stays: bool
) -> None:
    up: list[bool] = []
    close_window = AsyncMock(side_effect=BrowserError("the Chrome window did not quit", {}) if stays else None)
    monkeypatch.setattr(handoff, "_OPEN", "/usr/bin/true")
    monkeypatch.setattr(handoff, "_POLL_S", 0.05)
    monkeypatch.setattr(handoff, "own_app", lambda channel: tmp_path)
    monkeypatch.setattr(handoff, "fit_profile", AsyncMock())
    monkeypatch.setattr(handoff, "keep_session_cookies", lambda profile: None)
    monkeypatch.setattr(handoff, "read_keychain_mode", lambda profile: None)
    monkeypatch.setattr(handoff, "chrome_arguments", lambda *_: ["chrome", _URL])
    monkeypatch.setattr(handoff, "profile_holder_pid", lambda profile: 77 if up else None)
    monkeypatch.setattr(handoff, "close_window", close_window)

    call: asyncio.Task[int] = asyncio.create_task(handoff.open_window(tmp_path, _URL, "chrome"))
    await asyncio.sleep(0.1)
    call.cancel()
    up.append(True)  # Chrome takes the profile after the call was stopped

    with capture_logs() as logs, pytest.raises(asyncio.CancelledError):
        await call
    close_window.assert_awaited_once_with(tmp_path, 77)
    # A window that stays holds the profile: the log says which.
    left = [(one["pid"], one["profile"]) for one in logs if one["event"] == "browser_handoff_window_left"]
    assert left == ([(77, str(tmp_path))] if stays else [])


def test_the_title_dots_browser_saw_is_a_challenges_in_any_language(tmp_path: Path) -> None:
    now: float = time.time()
    _history(tmp_path, [(_URL, "Un instant…", now + 1)])

    assert handoff.window_shows(tmp_path, _URL, now, "Un instant…") == "challenge"
    assert handoff.window_shows(tmp_path, _URL, now, None) == "page"


async def test_the_title_dots_browser_saw_goes_with_the_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = _session(tmp_path)
    tab = SimpleNamespace(challenged=True, page=SimpleNamespace(url=_URL))
    session._threads = cast(Any, {_THREAD: SimpleNamespace(tabs=[tab], active=0, lock=asyncio.Lock())})
    wait_passed = AsyncMock(return_value=_PASSED)
    monkeypatch.setattr(session, "_tab_title", AsyncMock(return_value="Un instant…"))
    monkeypatch.setattr(session, "_let_go", AsyncMock())
    monkeypatch.setattr(session, "open_url", AsyncMock(return_value=_view()))
    monkeypatch.setattr(browser, "open_window", AsyncMock(return_value=77))
    monkeypatch.setattr(browser, "wait_passed", wait_passed)
    monkeypatch.setattr(browser, "close_window", AsyncMock())

    await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), None, _unwritten)

    assert wait_passed.await_args is not None and wait_passed.await_args.args[-2] == "Un instant…"


async def test_the_title_kept_on_the_card_goes_with_the_window_when_dots_tab_is_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4080: the owner is ready hours later, when no tab of Dot's stands on the challenge page any more."""
    session = _session(tmp_path)
    wait_passed = AsyncMock(return_value=_PASSED)
    monkeypatch.setattr(session, "_let_go", AsyncMock())
    monkeypatch.setattr(session, "open_url", AsyncMock(return_value=_view()))
    monkeypatch.setattr(browser, "open_window", AsyncMock(return_value=77))
    monkeypatch.setattr(browser, "wait_passed", wait_passed)
    monkeypatch.setattr(browser, "close_window", AsyncMock())

    await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), "Un instant…", _unwritten)

    assert wait_passed.await_args is not None and wait_passed.await_args.args[-2] == "Un instant…"


async def test_the_window_is_quit_also_when_the_wait_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = _session(tmp_path)
    close_window = AsyncMock()
    monkeypatch.setattr(session, "_let_go", AsyncMock())
    monkeypatch.setattr(browser, "open_window", AsyncMock(return_value=77))
    monkeypatch.setattr(browser, "wait_passed", AsyncMock(side_effect=asyncio.CancelledError()))
    monkeypatch.setattr(browser, "close_window", close_window)

    with pytest.raises(asyncio.CancelledError):
        await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), None, _unwritten)

    close_window.assert_awaited_once_with(tmp_path, 77)
    session._require_not_handed_over()


def _window_that_ends(monkeypatch: pytest.MonkeyPatch, session: BrowserSession, ended: handoff.WindowEnd) -> None:
    """The plain window ends as ``ended`` says, and Dot's browser shows the page with no challenge after it."""
    monkeypatch.setattr(session, "_let_go", AsyncMock())
    monkeypatch.setattr(session, "open_url", AsyncMock(return_value=_view()))
    monkeypatch.setattr(browser, "open_window", AsyncMock(return_value=77))
    monkeypatch.setattr(browser, "wait_passed", AsyncMock(return_value=ended))
    monkeypatch.setattr(browser, "close_window", AsyncMock())


@pytest.mark.parametrize(("challenge", "passed"), [(None, False), (_CHALLENGE, True)])
async def test_a_window_whose_time_ran_out_says_nothing_of_a_check_inside_a_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, challenge: str | None, passed: bool
) -> None:
    """Such a page looks the same with its check passed or not; a challenge page that is gone was passed."""
    session = _session(tmp_path)
    _window_that_ends(monkeypatch, session, handoff.WindowEnd(False, "the check was not passed within 30 s", True))

    outcome = await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), challenge, _unwritten)

    assert (outcome.passed, outcome.timed_out) == (passed, True)


def _held_session(tmp_path: Path) -> tuple[BrowserSession, RemoteHold]:
    app = load_default_config()
    hold = _hold()
    config = app.browser.model_copy(update={"mode": "own"})
    return BrowserSession(config, app.server, tmp_path, tmp_path, no_runs_at_work, owner_hold=hold), hold


async def test_the_owner_passes_the_check_from_the_phone_and_dots_browser_opens_once_they_give_the_mac_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, hold = _held_session(tmp_path)
    _phone(hold)()  # "Use the Mac" on the phone, before the window is up
    _window_that_ends(monkeypatch, session, _PASSED)
    held: list[bool] = []

    async def wait_passed(*_: object) -> handoff.WindowEnd:
        asyncio.get_running_loop().call_later(0.05, _drop, hold)
        return _PASSED

    async def open_url(*_: object) -> PageView:
        held.append(hold.lease is not None)
        return _view()

    monkeypatch.setattr(browser, "wait_passed", wait_passed)
    monkeypatch.setattr(session, "open_url", open_url)

    outcome = await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), None, _unwritten)

    assert outcome.passed
    assert held == [False]


async def test_a_mac_the_owner_goes_on_using_leaves_the_page_for_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, hold = _held_session(tmp_path)
    _phone(hold)()
    _window_that_ends(monkeypatch, session, _PASSED)
    monkeypatch.setattr(browser, "_GIVEN_BACK_WAIT_S", 0.0)

    outcome = await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), None, _unwritten)

    assert (outcome.passed, outcome.view) == (True, None)
    # How the window ended is known, whether the check is passed is for the page to show.
    said = tools.render_handoff(outcome)
    assert said.startswith("The owner's window ended") and "open it later, which shows whether" in said


async def test_a_window_opens_beside_the_owners_hold_and_not_beside_unfinished_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, hold = _held_session(tmp_path)
    _window_that_ends(monkeypatch, session, _PASSED)
    hold.fence_shell_restart()  # a command of before a restart may still be at work

    with pytest.raises(DesktopInputPaused, match="managed shell"):
        await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), None, _unwritten)


async def test_a_handoff_is_refused_while_another_chat_works_in_the_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = load_default_config()
    config = app.browser.model_copy(update={"mode": "own"})
    session = BrowserSession(config, app.server, tmp_path, tmp_path, lambda: frozenset({"other", _THREAD}))
    session._threads = cast(Any, {name: SimpleNamespace(lock=asyncio.Lock()) for name in ("other", _THREAD)})
    let_go = AsyncMock()
    monkeypatch.setattr(session, "_let_go", let_go)

    with pytest.raises(BrowserError, match="other chats"):
        await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), None, _unwritten)

    let_go.assert_not_awaited()


@pytest.mark.parametrize("which", ["the owner's Chrome", "Incognito"])
async def test_only_a_profile_of_dots_own_chrome_that_keeps_its_cookies_is_handed_over(
    tmp_path: Path, which: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    session = _session(browser_incognito_dir()) if which == "Incognito" else _session(tmp_path, mode="attach")
    let_go = AsyncMock()
    monkeypatch.setattr(session, "_let_go", let_go)
    monkeypatch.setattr(browser, "open_window", AsyncMock(side_effect=AssertionError("a window opened")))

    with pytest.raises(BrowserError):
        await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock(), None, _unwritten)

    let_go.assert_not_awaited()


def _unfinished(failures: int = 0, result: str = "unfinished") -> HumanCheckOutcome:
    return HumanCheckOutcome(
        result=cast(Any, result),
        kind="turnstile",
        role="checkbox",
        box=None,
        text="",
        seconds=1.0,
        did=("clicked the checkbox",),
        note="still there",
        failures=failures,
    )


def test_tries_on_a_check_are_counted_for_the_chat_and_the_host(tmp_path: Path) -> None:
    session = _session(tmp_path)
    assert session._counted(_THREAD, _URL, _unfinished(), True).failures == 1
    assert session._counted(_THREAD, _URL, _unfinished(), True).failures == 2
    assert session._counted("thread-2", _URL, _unfinished(), True).failures == 1
    assert session._counted(_THREAD, "https://other.example/", _unfinished(), True).failures == 1
    assert session._counted(_THREAD, _URL, _unfinished(), True).failures == 3
    # A page that is no challenge any more starts the count again.
    assert session._counted(_THREAD, _URL, _unfinished(result="passed"), False).failures == 0
    assert session._counted(_THREAD, _URL, _unfinished(), True).failures == 1


def test_a_check_inside_a_page_is_counted_as_a_challenge_page_is(tmp_path: Path) -> None:
    """Item 4080: only a challenge page was counted, so a box in a form was tried without end."""
    session = _session(tmp_path)
    assert [session._counted(_THREAD, _URL, _unfinished(), False).failures for _ in range(3)] == [1, 2, 3]
    assert session._counted(_THREAD, _URL, _unfinished(result="passed"), False).failures == 0


def test_a_picture_after_a_picture_is_a_try_that_failed(tmp_path: Path) -> None:
    """Item 4080: the first picture is the check going on; the next one says that the answer to it did not pass."""
    session = _session(tmp_path)
    asked = _unfinished(result="challenge")
    assert [session._counted(_THREAD, _URL, asked, False).failures for _ in range(4)] == [0, 1, 2, 3]


async def test_a_challenge_page_that_went_on_before_the_first_read_is_passed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _session(tmp_path)
    tab = SimpleNamespace(challenged=True, page=SimpleNamespace(url=_URL))

    @asynccontextmanager
    async def acting(thread_id: str, *, opens: bool) -> AsyncIterator[object]:
        yield SimpleNamespace()

    async def nothing_left(*_: object) -> HumanCheckOutcome:
        tab.challenged = False
        return HumanCheckOutcome(result="none", kind="", role="", box=None, text="", seconds=0.5)

    monkeypatch.setattr(session, "_acting", acting)
    monkeypatch.setattr(session, "_current_tab", AsyncMock(return_value=tab))
    monkeypatch.setattr(session, "_enforce_landing", AsyncMock())
    monkeypatch.setattr(session, "_settle", AsyncMock())
    monkeypatch.setattr(session, "_tab_title", AsyncMock(return_value="Sign in"))
    monkeypatch.setattr(session, "_changes_view", AsyncMock(return_value=_view()))
    monkeypatch.setattr(browser, "pass_human_check", nothing_left)

    outcome = await session.human_check(_THREAD, 5.0, False)

    assert outcome.result == "passed"
    assert outcome.view is not None and not outcome.view.challenge


def _context(browser_of: object) -> ToolContext:
    return ToolContext(
        browser=cast(Any, browser_of),
        run_id="run-1",
        agent_id=None,
        thread_id=_THREAD,
        mode="task",
        approvals="ask",
        questions="leave",
        workspace=Path(),
        gate=cast(Any, SimpleNamespace(add_instruction=lambda text: None)),
        cancel=asyncio.Event(),
        output_chars=4_000,
        facts=new_facts,
        runtime=cast(Any, SimpleNamespace(bus=object(), config=load_default_config())),
    )


class _Checks:
    """The run's gate as the check's tools use it: what was left to the owner, and what they are ready to pass."""

    def __init__(self, how: str, ready: CheckToPass | None) -> None:
        self.left: list[CheckToPass] = []
        self._how: str = how
        self._ready: CheckToPass | None = ready

    async def leave_check(self, info: ActionInfo, check: CheckToPass) -> LeftCheck:
        self.left.append(check)
        return LeftCheck(how=cast(Any, self._how), approval_id=None if self._how == "unkept" else "apr_1")

    def ready_check(self, host: str) -> CheckToPass | None:
        return self._ready if self._ready is not None and self._ready.host == host else None

    def check_window_opened(self, host: str) -> None:
        self._ready = None


def _browser(outcome: HumanCheckOutcome, handed: HandoffOutcome, challenge: str | None) -> SimpleNamespace:
    async def hand_off(url_of: str, url: str, timeout_s: float, hide: bool, tell: Any, *_: object) -> HandoffOutcome:
        await tell()
        return handed

    return SimpleNamespace(
        human_check=AsyncMock(return_value=outcome),
        hand_off=AsyncMock(side_effect=hand_off),
        current_url=lambda thread_id: _URL,
        challenge_title_at=AsyncMock(return_value=challenge),
        require_window=lambda url: None,
    )


def _handed(passed: bool, timed_out: bool) -> HandoffOutcome:
    return HandoffOutcome(
        passed=passed, note="how it ended", timed_out=timed_out, seconds=12.0, view=_view(challenge=not passed)
    )


async def _call(tool: RegisteredTool, args: JsonObject, browser_of: object, gate: _Checks) -> ToolResult:
    ctx = replace(_context(browser_of), gate=cast(Any, gate))
    return await (await tool.prepare(args, ctx)).run(ctx)


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The titles and words of the notifications sent."""
    sent: list[tuple[str, str]] = []

    async def tell_owner(bus: object, title: str, text: str, url: str, kind: str, subject: str) -> None:
        sent.append((title, text))

    monkeypatch.setattr(tools, "tell_owner", tell_owner)
    return sent


@pytest.mark.parametrize("challenge", [_CHALLENGE, None])
async def test_the_third_try_that_does_not_pass_leaves_a_card_and_the_run_goes_on(
    told: list[tuple[str, str]], challenge: str | None
) -> None:
    """Item 4080: no window opens and nothing waits for the owner."""
    gate = _Checks("left", None)
    browser_of = _browser(_unfinished(failures=3), _handed(True, False), challenge)

    result = await _call(tools._captcha_tool(), {}, browser_of, gate)

    browser_of.hand_off.assert_not_awaited()
    assert told == []
    assert gate.left == [CheckToPass(url=_URL, challenge=challenge)]
    assert "3 tries in a row" in result.text
    assert "waits for the user on a card (apr_1)" in result.text
    assert "Go on with the rest of the work" in result.text
    assert result.untrusted


async def test_a_try_before_the_third_says_which_it_is_and_leaves_nothing(told: list[tuple[str, str]]) -> None:
    gate = _Checks("left", None)

    result = await _call(tools._captcha_tool(), {}, _browser(_unfinished(failures=2), _handed(True, False), None), gate)

    assert (gate.left, told) == ([], [])
    assert "Try 2 of 3" in result.text


async def test_a_check_no_window_can_take_is_said_and_not_left(told: list[tuple[str, str]]) -> None:
    gate = _Checks("left", None)
    browser_of = _browser(_unfinished(failures=3), _handed(True, False), None)

    def refuse(url: str) -> None:
        raise BrowserError("in your Chrome, pass the check in its tab", {})

    browser_of.require_window = refuse
    result = await _call(tools._captcha_tool(), {}, browser_of, gate)

    assert gate.left == []
    assert "in your Chrome, pass the check in its tab" in result.text


async def test_a_page_is_handed_over_only_once_the_owner_is_ready(told: list[tuple[str, str]]) -> None:
    gate = _Checks("left", None)
    browser_of = _browser(_unfinished(), _handed(True, False), None)

    result = await _call(tools._handoff_tool(), {"url": _URL}, browser_of, gate)

    browser_of.hand_off.assert_not_awaited()
    assert [check.url for check in gate.left] == [_URL]
    assert "waits for the user on a card" in result.text


async def test_the_owners_yes_opens_the_window_once(told: list[tuple[str, str]]) -> None:
    gate = _Checks("left", CheckToPass(url=_URL, challenge=_CHALLENGE))
    browser_of = _browser(_unfinished(), _handed(True, False), None)

    result = await _call(tools._handoff_tool(), {"url": _URL}, browser_of, gate)

    browser_of.hand_off.assert_awaited_once()
    assert browser_of.hand_off.await_args.args[1] == _URL
    assert browser_of.hand_off.await_args.args[5] == _CHALLENGE
    assert told[0][0] == "Tarayıcıda doğrulamayı geç"
    assert "shop.example" in told[0][1] and "kendiliğinden kapanır" in told[0][1]
    assert "Dot's browser is on the page again" in result.text
    assert gate.left == [] and gate.ready_check("shop.example") is None
    assert result.untrusted


async def test_a_window_whose_time_ran_out_leaves_the_card_again(told: list[tuple[str, str]]) -> None:
    gate = _Checks("left", CheckToPass(url=_URL, challenge=None))

    result = await _call(
        tools._handoff_tool(), {"url": _URL}, _browser(_unfinished(), _handed(False, True), None), gate
    )

    assert "sohbete yaz" in told[0][1]  # a check inside a page ends when the owner says so
    assert [check.url for check in gate.left] == [_URL]
    assert "The check is not passed" in result.text and "on a card (apr_1)" in result.text


async def test_the_card_is_left_again_also_while_the_owner_goes_on_using_the_mac(told: list[tuple[str, str]]) -> None:
    gate = _Checks("left", CheckToPass(url=_URL, challenge=None))
    unseen = _handed(False, True).model_copy(update={"view": None})

    result = await _call(tools._handoff_tool(), {"url": _URL}, _browser(_unfinished(), unseen, None), gate)

    assert [check.url for check in gate.left] == [_URL]
    assert "still use the Mac from the phone" in result.text and "on a card (apr_1)" in result.text


@pytest.mark.parametrize("opened", [True, False])
async def test_a_yes_is_used_by_the_window_it_opened_and_by_no_call_that_opened_none(
    told: list[tuple[str, str]], opened: bool
) -> None:
    gate = _Checks("left", CheckToPass(url=_URL, challenge=None))
    browser_of = _browser(_unfinished(), _handed(True, False), None)

    async def hand_off(url_of: str, url: str, timeout_s: float, hide: bool, tell: Any, *_: object) -> HandoffOutcome:
        if opened:
            await tell()
        raise BrowserError("the Chrome window did not quit", {})

    browser_of.hand_off = hand_off
    with pytest.raises(BrowserError):
        await _call(tools._handoff_tool(), {"url": _URL}, browser_of, gate)

    assert (gate.ready_check("shop.example") is None) is opened


async def test_a_hold_from_the_phone_does_not_keep_the_owners_own_window_away(told: list[tuple[str, str]]) -> None:
    """Item 4080: the owner taps "I'm ready" and "Use the Mac", and the window comes up under their hand."""
    hold = _hold()
    _phone(hold)()
    gate = _Checks("left", CheckToPass(url=_URL, challenge=None))
    browser_of = _browser(_unfinished(), _handed(True, False), None)
    browser_of.holds_back = lambda thread_id: False
    browser_of.held_back = lambda thread_id, text, **_: text
    runtime = SimpleNamespace(bus=object(), config=load_default_config(), desktop=SimpleNamespace(remote_hold=hold))
    ctx = replace(_context(browser_of), gate=cast(Any, gate), runtime=cast(Any, runtime))

    call = await tools.browser_tool(tools._handoff_tool()).prepare({"url": _URL}, ctx)
    result = await call.run(ctx)

    browser_of.hand_off.assert_awaited_once()
    assert "Dot's browser is on the page again" in result.text


@pytest.mark.parametrize(
    ("url", "left"),
    [
        ("https://shop.example/cart?item=4&page=2", "https://shop.example/cart?item=4&page=2"),
        ("https://shop.example/reset?token=abc123", "https://shop.example/reset"),
        ("https://shop.example/login?user=ada&password=x", "https://shop.example/login"),
        ("https://shop.example/#access_token=abc123", "https://shop.example/"),
        ("https://shop.example/x?page=2#c4x", "https://shop.example/x?page=2"),
        ("https://shop.example/find?q=held-value-of-dots", "https://shop.example/find"),
        ("https://shop.example/u/held-value-of-dots/edit?page=2", "https://shop.example/"),
        ("https://ada:hunter2@shop.example/cart", "https://shop.example/cart"),
        ("https://a-key-of-adas@shop.example/cart?item=4", "https://shop.example/cart?item=4"),
        ("https://shop.example/go?next=https%3A%2F%2Fid.example%2Fcb%3Ftoken%3Dabc123", "https://shop.example/go"),
        ("https://shop.example/go?next=https%253A%252F%252Fid.example%253Ftoken%253Dabc123", "https://shop.example/go"),
        ("https://shop.example/go?next=https%3A%2F%2Fada%3Ahunter2%40id.example%2F", "https://shop.example/go"),
        (f"https://shop.example/go?a=%{'25' * 9}41", "https://shop.example/go"),
        # What signs in, by other names and strokes, and what nobody wrote: a reset link's path, a link's signature.
        ("https://shop.example/cb?code=4f&state=x", "https://shop.example/cb"),
        ("https://shop.example/f?X-Amz-Signature=9a", "https://shop.example/f"),
        ("https://shop.example/go?next=https:\\\\ada:hunter2@id.example", "https://shop.example/go"),
        ("https://shop.example/go?next=https%3A%5C%5Cada%3Ahunter2%40id.example", "https://shop.example/go"),
        ("https://shop.example/open?ref=c4x1234567890abcdef1234", "https://shop.example/open"),
        ("https://shop.example/reset/MQ/c4x1234567890abcdef1234/", "https://shop.example/"),
        (
            "https://shop.example/how-to-fix-10-things-in-2026?gh_jid=4012345",
            "https://shop.example/how-to-fix-10-things-in-2026?gh_jid=4012345",
        ),
        # A name that only looks like another shows what it is; a port and an address of numbers stay.
        ("https://\u0430pple.example/x", "https://xn--pple-43d.example/x"),
        ("https://shop.example:8443/x", "https://shop.example:8443/x"),
        ("http://[::1]:8443/x", "http://[::1]:8443/x"),
        # What a page can write that is no address, or one in another some thousand times over.
        ("https://shop.example/go?next=%2F%2F%5B%3F", "https://shop.example/go?next=%2F%2F%5B%3F"),
        (f"https://shop.example/go?{'a=?' * 2000}", f"https://shop.example/go?{'a=?' * 2000}"),
        # The page Google shows its check on needs the address it came from.
        (
            "https://www.google.com/sorry/index?continue=https://www.google.com/search%3Fq%3Dtrains&q=EgRb",
            "https://www.google.com/sorry/index?continue=https://www.google.com/search%3Fq%3Dtrains&q=EgRb",
        ),
    ],
)
async def test_a_check_is_left_with_an_address_that_holds_no_secret(
    told: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch, url: str, left: str
) -> None:
    """The card, the events and the run read it, and the window opens it: a check is its site's."""
    monkeypatch.setattr(tools, "known_secrets", lambda *, filled: ("held-value-of-dots",))
    gate = _Checks("left", None)
    browser_of = _browser(_unfinished(failures=3), _handed(True, False), None)
    browser_of.current_url = lambda thread_id: url

    await _call(tools._captcha_tool(), {}, browser_of, gate)

    assert gate.left == [CheckToPass(url=left, challenge=None)]


@pytest.mark.parametrize(
    "title", ["Just a moment, " + "x" * 200, "Just a moment, held-value-of-dots"], ids=["long", "holds a secret"]
)
async def test_a_title_the_page_chose_is_not_left_as_a_challenges(
    told: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch, title: str
) -> None:
    """The card's events and the phone read it: a text of the page's own is none of a challenge."""
    monkeypatch.setattr(tools, "known_secrets", lambda *, filled: ("held-value-of-dots",))
    gate = _Checks("left", None)

    await _call(tools._captcha_tool(), {}, _browser(_unfinished(failures=3), _handed(True, False), title), gate)

    assert gate.left == [CheckToPass(url=_URL, challenge=None)]


async def test_the_window_opens_the_page_of_the_card_whatever_page_of_the_site_is_asked_for(
    told: list[tuple[str, str]],
) -> None:
    """The owner said yes to the page their card named (item 4080, the third review)."""
    gate = _Checks("left", CheckToPass(url=_URL, challenge=None))
    browser_of = _browser(_unfinished(), _handed(False, True), None)

    await _call(tools._handoff_tool(), {"url": "https://shop.example/account/delete?sure=1"}, browser_of, gate)

    assert browser_of.hand_off.await_args.args[1] == _URL
    assert [check.url for check in gate.left] == [_URL]


async def test_only_what_the_owner_wrote_in_the_chat_ends_the_wait_for_their_window() -> None:
    """Their yes to another card said nothing of this check, and closed the window under their hand."""
    inbox = RunInbox()
    ctx = replace(_context(SimpleNamespace()), owner_words=inbox)
    inbox.put_nowait(UserInput(text="before", files=(), question_id=None, vouches=True, said="before"))
    wrote = tools._owner_wrote(ctx)

    inbox.put_nowait(UserInput(text="yes", files=(), question_id="apr_2", vouches=False, said=""))
    assert not wrote()
    inbox.put_nowait(UserInput(text="done", files=(), question_id=None, vouches=True, said="done"))
    assert wrote() and not inbox.owner_unread()


def test_the_owners_ready_opens_a_window_for_a_while_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """A run that comes to it after a long step leaves a new card: nobody would be at the window."""
    clock: list[float] = [1_000.0]
    monkeypatch.setattr(gate_module, "time", SimpleNamespace(monotonic=time.monotonic, time=lambda: clock[0]))
    gate: RunGate = RunGate.__new__(RunGate)
    gate._ready_checks = {}
    check = CheckToPass(url=_URL, challenge=None)

    # Counted from when they said it: the word waited ten minutes in the chat's queue for the run at work.
    gate.ready_for_check(check, clock[0] - 600.0)

    assert gate.ready_check("shop.example") == check and gate.ready_check("other.example") is None
    clock[0] += READY_TTL_S - 600.0
    assert gate.ready_check("shop.example") is None


def test_a_card_carries_its_check_and_its_site_keeps_one() -> None:
    check = CheckToPass(url=_URL, challenge=_CHALLENGE)
    assert check_of({"summary": "x", **check_args(check)}) == check
    assert check_of({"summary": "x"}) is None
    assert check_digest("shop.example") == check_digest(CheckToPass(url=f"{_URL}?next=1", challenge=None).host)
    assert check_digest("shop.example") != check_digest("other.example")


@pytest.mark.parametrize(
    ("how", "said"),
    [
        ("left", "waits for the user on a card (apr_1)"),
        ("waits", "on a card already"),
        ("skipped", "skipped"),
        ("unkept", "could not be left"),
    ],
)
def test_a_check_left_to_the_owner_never_stops_the_run(how: str, said: str) -> None:
    text = left_check_text(LeftCheck(how=cast(Any, how), approval_id="apr_1"), "shop.example")
    assert said in text
    assert "Do not open this page again by yourself. Go on with the rest of the work" in text
