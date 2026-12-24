"""A Cloudflare challenge is known, pressed with a pointer that travels to it, and handed to the owner in a plain window
when it does not pass (item 4071)."""

import asyncio
import math
import random
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from structlog.testing import capture_logs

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
from dotagent.tools import browser as tools
from dotagent.tools.context import ToolContext

_URL: str = "https://shop.example/users/sign_in"
_THREAD: str = "thread-1"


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


async def test_a_press_travels_to_its_pixel_over_eight_to_twelve_points(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pointer, "_BETWEEN_S", (0.0, 0.0))
    random.seed(4071)
    for _ in range(100):
        mouse = _Mouse()
        await pointer.press_at(cast(Any, SimpleNamespace(mouse=mouse)), 200.0, 320.0)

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

    await pointer.drag(cast(Any, SimpleNamespace(mouse=mouse)), (50.0, 60.0), (250.0, 60.0))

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


def test_an_empty_profile_shows_nothing(tmp_path: Path) -> None:
    assert handoff.window_shows(tmp_path, _URL, time.time()) == "nothing"


@pytest.mark.parametrize(
    ("title", "shown"),
    [("Just a moment...", "challenge"), ("Bir dakika lütfen...", "challenge"), ("Sign in", "page"), ("", "nothing")],
)
def test_the_title_of_the_sites_last_visit_says_what_stands_there(tmp_path: Path, title: str, shown: str) -> None:
    now: float = time.time()
    _history(tmp_path, [(_URL, title, now + 1)])

    assert handoff.window_shows(tmp_path, _URL, now) == shown


def test_a_visit_before_the_window_or_of_another_site_says_nothing(tmp_path: Path) -> None:
    now: float = time.time()
    _history(tmp_path, [(_URL, "Sign in", now - 3_600), ("https://other.example/", "Other", now + 1)])

    assert handoff.window_shows(tmp_path, _URL, now) == "nothing"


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

    assert handoff.window_shows(tmp_path, _URL, now) == shown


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


async def test_a_page_after_the_challenge_was_read_is_passed_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(handoff, "_SETTLE_S", 60.0)
    read = _window(monkeypatch, ["nothing", "challenge", "page"])

    passed, how = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0)

    assert (passed, how) == (True, "the page opened past its check")
    assert read == ["nothing", "challenge", "page"]


async def test_a_title_with_no_challenge_before_it_must_stand_before_it_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first read can hold the title the address had at an earlier visit, before the window has written the
    challenge's: the owner is not to lose the window then."""
    monkeypatch.setattr(handoff, "_SETTLE_S", 0.2)
    _window(monkeypatch, ["page", "challenge"])

    passed, how = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 0.5)

    assert not passed
    assert "not passed within" in how


async def test_a_page_that_never_shows_a_challenge_counts_once_it_has_stood(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(handoff, "_SETTLE_S", 0.1)
    read = _window(monkeypatch, ["page"])

    passed, _how = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0)

    assert passed
    assert len(read) > 3


async def test_a_window_the_owner_quits_is_judged_by_what_it_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(handoff, "_SETTLE_S", 60.0)
    _window(monkeypatch, ["challenge", "page"], quit_after=1)
    assert (await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0))[0]

    _window(monkeypatch, ["challenge"], quit_after=1)
    passed, how = await handoff.wait_passed(tmp_path, _URL, 0.0, 77, 5.0)
    assert not passed
    assert how == "the window was closed before the check was passed"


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

    async def wait_passed(*_: object) -> tuple[bool, str]:
        steps.append("waited")
        # Nothing may start Dot's Chrome on the profile the window holds.
        with pytest.raises(BrowserError, match="plain window"):
            await session._launch_own()
        return True, "the page opened past its check"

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

    outcome = await session.hand_off(_THREAD, _URL, 30.0, False, tell)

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
    monkeypatch.setattr(browser, "wait_passed", AsyncMock(return_value=(True, "the page opened past its check")))
    monkeypatch.setattr(browser, "close_window", AsyncMock())

    outcome = await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock())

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
    monkeypatch.setattr(handoff, "chrome_app", lambda channel: tmp_path)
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
    assert handoff.window_shows(tmp_path, _URL, now) == "page"


async def test_the_title_dots_browser_saw_goes_with_the_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = _session(tmp_path)
    tab = SimpleNamespace(challenged=True, page=SimpleNamespace(url=_URL))
    session._threads = cast(Any, {_THREAD: SimpleNamespace(tabs=[tab], active=0, lock=asyncio.Lock())})
    wait_passed = AsyncMock(return_value=(True, "the page opened past its check"))
    monkeypatch.setattr(session, "_tab_title", AsyncMock(return_value="Un instant…"))
    monkeypatch.setattr(session, "_let_go", AsyncMock())
    monkeypatch.setattr(session, "open_url", AsyncMock(return_value=_view()))
    monkeypatch.setattr(browser, "open_window", AsyncMock(return_value=77))
    monkeypatch.setattr(browser, "wait_passed", wait_passed)
    monkeypatch.setattr(browser, "close_window", AsyncMock())

    await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock())

    assert wait_passed.await_args is not None and wait_passed.await_args.args[-1] == "Un instant…"


async def test_the_window_is_quit_also_when_the_wait_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = _session(tmp_path)
    close_window = AsyncMock()
    monkeypatch.setattr(session, "_let_go", AsyncMock())
    monkeypatch.setattr(browser, "open_window", AsyncMock(return_value=77))
    monkeypatch.setattr(browser, "wait_passed", AsyncMock(side_effect=asyncio.CancelledError()))
    monkeypatch.setattr(browser, "close_window", close_window)

    with pytest.raises(asyncio.CancelledError):
        await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock())

    close_window.assert_awaited_once_with(tmp_path, 77)
    session._require_not_handed_over()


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
        await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock())

    let_go.assert_not_awaited()


@pytest.mark.parametrize("changes", [{"mode": "attach"}, {"profile": "incognito"}])
async def test_only_a_profile_of_dots_own_chrome_that_keeps_its_cookies_is_handed_over(
    tmp_path: Path, changes: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _session(tmp_path, **changes)
    let_go = AsyncMock()
    monkeypatch.setattr(session, "_let_go", let_go)

    with pytest.raises(BrowserError):
        await session.hand_off(_THREAD, _URL, 30.0, False, AsyncMock())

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


def test_tries_on_a_challenge_page_are_counted_for_the_chat_and_the_host(tmp_path: Path) -> None:
    session = _session(tmp_path)
    assert session._counted(_THREAD, _URL, _unfinished(), True).failures == 1
    assert session._counted(_THREAD, _URL, _unfinished(), True).failures == 2
    # An image to solve is the check going on, not a try that failed.
    assert session._counted(_THREAD, _URL, _unfinished(result="challenge"), True).failures == 0
    assert session._counted("thread-2", _URL, _unfinished(), True).failures == 1
    assert session._counted(_THREAD, "https://other.example/", _unfinished(), True).failures == 1
    assert session._counted(_THREAD, _URL, _unfinished(), True).failures == 3
    # A page that is no challenge any more starts the count again.
    assert session._counted(_THREAD, _URL, _unfinished(result="passed"), False).failures == 0
    assert session._counted(_THREAD, _URL, _unfinished(), True).failures == 1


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


async def _captcha(outcome: HumanCheckOutcome, told: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch) -> Any:
    async def tell_owner(bus: object, title: str, text: str, url: str, kind: str, subject: str) -> None:
        told.append((title, text))

    async def hand_off(thread_id: str, url: str, timeout_s: float, hide: bool, tell: Any) -> HandoffOutcome:
        await tell()
        return HandoffOutcome(passed=True, note="the page opened past its check", seconds=12.0, view=_view())

    monkeypatch.setattr(tools, "tell_owner", tell_owner)
    browser_of = SimpleNamespace(
        human_check=AsyncMock(return_value=outcome),
        hand_off=AsyncMock(side_effect=hand_off),
        current_url=lambda thread_id: _URL,
    )
    ctx = _context(browser_of)
    call = await tools._captcha_tool().prepare({}, ctx)
    return await call.run(ctx), browser_of


async def test_the_third_try_that_does_not_pass_hands_the_page_to_the_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    told: list[tuple[str, str]] = []

    result, browser_of = await _captcha(_unfinished(failures=3), told, monkeypatch)

    browser_of.hand_off.assert_awaited_once()
    assert browser_of.hand_off.await_args.args[1] == _URL
    assert told[0][0] == "Tarayıcıda doğrulamayı geç"
    assert "shop.example" in told[0][1]
    assert "3 tries in a row" in result.text
    assert "Dot's browser is on the page again" in result.text
    assert result.untrusted


async def test_a_try_before_the_third_says_which_it_is_and_hands_nothing_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    told: list[tuple[str, str]] = []

    result, browser_of = await _captcha(_unfinished(failures=2), told, monkeypatch)

    browser_of.hand_off.assert_not_awaited()
    assert told == []
    assert "Try 2 of 3" in result.text
