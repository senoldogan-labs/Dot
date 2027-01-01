"""The browser connector: one Chrome for Dot, and for every conversation thread a set of tabs of its own.

The Chrome is either Dot's own (``mode = "own"``: started here on Dot's profile) or the one the user already has open
(``mode = "attach"``: connected to over the debugging port that Chrome 144 and later offer, see ``attach``). In the open
Chrome Dot only works in the tabs it opened itself, never touches the others, and leaves Chrome running when it lets go.

Operations of one thread are serialized by the thread's lock; threads run in parallel. Everything the model is shown is
produced here as value types (``PageView``, ``ActOutcome``, ``TextView``); rendering and policy live elsewhere.
"""

import asyncio
import base64
import contextlib
import math
import os
import re
import secrets
import time
from collections import Counter, deque
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Coroutine,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import AbstractContextManager, asynccontextmanager, suppress
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Literal
from urllib.parse import unquote_plus, urldefrag, urlsplit, urlunsplit

from playwright.async_api import (
    Browser,
    BrowserContext,
    CDPSession,
    ConsoleMessage,
    Cookie,
    Dialog,
    Download,
    Page,
    Playwright,
    Request,
    Response,
    Route,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame as PlaywrightFrame
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from pydantic import JsonValue

from dotagent.browser import ledger
from dotagent.browser.attach import INSPECT_PAGE, DebugEndpoint, endpoint_url, read_debug_endpoint, redact_endpoint
from dotagent.browser.carry import fit_profile, undo_cut_off
from dotagent.browser.challenge import challenge_title
from dotagent.browser.channels import is_real_chrome
from dotagent.browser.console import console_lines
from dotagent.browser.devtools import devtools_switches, port_is_taken, port_taken
from dotagent.browser.driver import (
    MAY_HAVE_LANDED,
    NEVER_PRESSED,
    PAGE_TEXT_CHARS,
    SCRIPT_VALUE_CHARS,
    BackStep,
    Navigation,
    PageLines,
    Pulse,
    StepResult,
    TextWaitEnd,
    aim,
    any_field,
    bring_to_front,
    capture_page,
    cookie_secrets,
    cut_masked,
    document_address,
    document_of,
    draws_within,
    element_now,
    fill_login_field,
    focus_landed,
    forget_history,
    go_back,
    holds_field_focus,
    holds_secret_field,
    install_consent_handler,
    keep_focused,
    let_page_turn,
    measure_viewport,
    navigate,
    no_dialog_open,
    page_pulse,
    page_title,
    payment_field,
    pressed_now,
    put_in_every_frame,
    run_script,
    run_step,
    screenshot_jpeg,
    scroll_page,
    shows_filled,
    stored_for,
    stored_in,
    tab_answers,
    text_in_frames,
    text_shown,
    told_cut,
    unname_window,
    upload_files,
    visible_text,
    wait_dom_quiet,
    wait_for_text_or_dialog,
    window_name,
)
from dotagent.browser.extract import ExtractedRecords, extract_records, render_records
from dotagent.browser.form_frames import FormFrames
from dotagent.browser.handoff import WindowEnd, close_window, open_window, wait_passed
from dotagent.browser.human_check import PressGuard, pass_human_check, went_on
from dotagent.browser.keychain import KeychainMode, keychain_switches, playwright_defaults_to_drop, read_keychain_mode
from dotagent.browser.labels import mark_screenshot
from dotagent.browser.look import PageLook, color_scheme
from dotagent.browser.network import Fetched, answer_text, call_lines, hidden_address
from dotagent.browser.own_app import LAUNCH_ARGS, SWITCHES_LEFT_OUT, app_program, own_app
from dotagent.browser.pages import (
    READ_METHODS,
    DownloadLimits,
    EarlyEvents,
    Lineage,
    Lineages,
    Tab,
    ThreadTabs,
    add_note,
    answer_held,
    answer_unowned_dialog,
    attach_handlers,
    cancel_held,
    chrome_lists,
    missing_tab,
    note_closed,
    page_family,
    page_target_id,
    save_held,
    sent_to_its_site,
    taken_in,
    target_id_of,
    unhanded_tab,
    watch_births,
    watch_downloads,
)
from dotagent.browser.payment_guard import PAYMENT_GUARD_BINDING, PAYMENT_GUARD_SCRIPT, PAYMENT_GUARD_TELL
from dotagent.browser.pdfs import FetchedPdf, ShownPdf, download_in, fetch_pdf, shown_pdfs
from dotagent.browser.pointer import watched
from dotagent.browser.profile_lock import (
    ask_handover,
    handover_asked,
    held_for_start,
    profile_holder_pid,
    started_by_dot,
    withdraw_handover,
)
from dotagent.browser.profiles import (
    clear_session_files,
    empty_incognito,
    keep_session_cookies,
    profile_dir,
    save_opened_pdfs,
    write_default_zoom,
)
from dotagent.browser.remote_input import (
    BACK_S,
    Go,
    InputResult,
    PageEvent,
    Pressed,
    ScreenHold,
    dispatch,
    let_go,
    pressed_in,
    with_modifier,
)
from dotagent.browser.render import describe_step
from dotagent.browser.safety import (
    UrlVerdict,
    check_browser_url,
    keys_go_to,
    may_press,
    parse_element,
    request_verdict,
    submits_field,
    submits_unnamed,
)
from dotagent.browser.snapshot import (
    HIDDEN_VALUE,
    SnapshotLine,
    bare_frame_at,
    controls_near,
    count_refs,
    diff_views,
    find_lines,
    line_for_ref,
    link_lines,
    overlay_lines,
    prefer_diff,
    redrawn_ref,
    refs_at_point,
    render_diff,
    render_lines,
    shown_under,
    squeeze_text,
    viewport_filter,
)
from dotagent.browser.types import (
    PAGE_UNCHANGED,
    ActOutcome,
    Approved,
    Attachment,
    FindResult,
    Frame,
    HandoffOutcome,
    HeldValue,
    HumanCheckOutcome,
    LoginHeld,
    PageView,
    Pointed,
    PointerGone,
    Screenshot,
    ScriptRun,
    SecretField,
    SecretFieldCheck,
    Step,
    StepReport,
    TabSummary,
    TextView,
    TextWait,
    VaultFieldKind,
    VaultFill,
    Viewport,
    first_matches,
)
from dotagent.browser.under_press import UnderPress, under_press
from dotagent.browser.upstream import ignore_repeated_frame_detach
from dotagent.browser.window import (
    FocusPermit,
    chrome_to_watch,
    focus_permit,
    focused_app,
    front_pid,
    give_focus_back,
    return_front,
    run_focus,
)
from dotagent.config import BrowserConfig, ServerConfig
from dotagent.core.errors import (
    ApprovalNoted,
    ApprovalParked,
    ApprovalRejected,
    BrowserError,
    DotError,
    ForbiddenUrlError,
    HandedOff,
    PolicyDenied,
    RefGoneError,
    RunConflict,
    StepNotSent,
    TabSilentError,
)
from dotagent.core.images import jpeg_of_size
from dotagent.core.logs import get_logger
from dotagent.core.noted import noted_in_batch_text
from dotagent.core.outcomes import (
    ADDRESS_SHOWN_BEFORE,
    PAGE_REACTED,
    TEXT_SHOWN_BEFORE,
    WRITTEN_BY_THE_BATCH,
    Dispatch,
    OutcomeCheck,
    SightEnd,
    echoes_written,
    gate_lost,
    holds_back,
    judge_sight,
    not_looked_for,
    page_did_not_react,
    page_reacted,
    url_shows,
)
from dotagent.core.paths import browser_incognito_dir
from dotagent.core.secret_forms import forget_forms
from dotagent.core.text import KNOWN_SECRET_MIN_CHARS, SECRET_MASK, short_address, truncate_middle
from dotagent.core.types import JsonObject
from dotagent.desktop.call_stop import WorkerStop
from dotagent.desktop.remote_hold import DesktopInputPaused, RemoteHold
from dotagent.desktop.types import AppInfo
from dotagent.policy.elements import Element, clicking_reasons, label_asks_to_pay
from dotagent.secrets import FILLED_KEPT_S, known_secrets
from dotagent.store.models import BrowserMode
from dotagent.vault.hosts import SameOrigin
from dotagent.vault.masking import MASK, Held, in_address, longest_form, mask_error, masked, masked_each, masked_json
from dotagent.web.addresses import is_private_text, non_public_address, unread_or_non_public

_log = get_logger("dotagent.browser.session")
# What a page that had not settled after an action that went through is said to be (the review of every module).
_UNSETTLED: str = (
    "the page was still loading when Dot stopped waiting: what was done went through, so do not repeat it; read the "
    "page again to see where it stands"
)

# The key of an upload error's context that says the page was given the files before it failed.
FILES_GIVEN: str = "files_given"
# How many step reports an error after a batch names (:func:`_steps_said`).
_SAID_STEPS: int = 10


def _steps_said(reports: Sequence[StepReport]) -> str | None:
    """The steps of a batch that went through, for an error said after them (``step 1 click e9 done``), ``None`` when
    none did."""
    done: list[str] = [f"step {report.index} {report.description}" for report in reports if report.outcome == "done"]
    if not done:
        return None
    more: str = f" and {len(done) - _SAID_STEPS} more" if len(done) > _SAID_STEPS else ""
    return "these steps went through: " + "; ".join(done[:_SAID_STEPS]) + more


async def _read_after(read: Awaitable[PageView], done: str | None) -> PageView:
    """The page read after an action that went through (``done`` says what), as it is when nothing did. A read that
    fails is said with what was done (the review of every module): raised alone, it told the run only that the call
    failed, and the run did the submit or the post again. A forbidden address is raised as it is."""
    try:
        return await read
    except ForbiddenUrlError:
        raise
    except BrowserError as error:
        if done is None:
            raise
        raise BrowserError(
            f"{done}; but reading the page after them failed ({error.message}): do not repeat what went through, "
            "read the page again with browser_snapshot",
            error.context,
        ) from error


async def _landing_after[T](landing: Awaitable[T], done: str | None) -> T:
    """A look at where the page landed after a batch (``done`` says what of it went through, ``None`` when nothing
    did). A forbidden address is raised with what went through (a review of 2026-11-19): raised alone, it told the
    run only that the page went where it may not, and the run did a submit that had gone through again."""
    try:
        return await landing
    except ForbiddenUrlError as error:
        if done is None:
            raise
        raise ForbiddenUrlError(
            f"{done}; do not repeat what went through; then {error.message}",
            error.url,
            error.reason,
            error.resource_type,
        ) from error


_REAP_INTERVAL_S: float = 60.0
# How long a tab that was asked to close is waited for before Chrome is asked again (item 4460).
_CLOSE_AGAIN_S: float = 0.25
# The longest one part of the reaper's round may take: a hold of the Mac asked for meanwhile waits for it (item 3773).
_TIDY_MOST_S: float = 60.0
# The screencast of a tab (``screencast``): JPEG quality, the longest edge, and how often a silent cast says so.
# 80 rather than 50 (item 1071): a page's small print zoomed on a phone stayed blotted at 50.
_CAST_QUALITY: int = 80
_CAST_MAX_EDGE: int = 1280
_CAST_POLL_S: float = 1.0


class _TabCast:
    """What comes of one tab that is cast, in its order: Chrome's frames and where Dot's pointer goes. The size of the
    page is Chrome's word with each frame, never the page's own, whose scripts may say anything."""

    def __init__(self) -> None:
        self.items: asyncio.Queue[JsonObject | Pointed] = asyncio.Queue()
        self.size: tuple[float, float] | None = None

    def pointed(self, x: float, y: float, click: bool) -> bool:
        """Take in a way of the pointer (:func:`dotagent.browser.pointer.watched`); whether it is in the picture."""
        if self.size is None or not (0 <= x <= self.size[0] and 0 <= y <= self.size[1]):
            return False
        self.items.put_nowait(Pointed(x=x, y=y, width=self.size[0], height=self.size[1], click=click))
        return True


def _cast_size(frame: JsonObject) -> tuple[float, float] | None:
    """The viewport of the page a cast ``frame`` shows, in CSS pixels, as Chrome says it with the frame."""
    metadata: JsonValue = frame.get("metadata")
    if not isinstance(metadata, dict):
        return None
    width, height = metadata.get("deviceWidth"), metadata.get("deviceHeight")
    if not isinstance(width, int | float) or not isinstance(height, int | float) or min(width, height) <= 0:
        return None
    return float(width), float(height)


# The longest a step waits for the tabs Chrome made for its page to be taken in by its thread (item 342). A site that
# makes a letter as it is asked for takes seconds (item 4455), and a run told to look again takes a turn of the model.
_POPUP_WAIT_S: float = 5.0
# How long after a file began to come in a view waits for it, so that the result of the step that began it says where it
# is (item 4455). A larger one is told by a later view, which does not wait for it again.
_FILE_WAIT_S: float = 5.0
# How long asking which document an element a card names stands in may take (item 4292).
_CARD_ADDRESS_MS: int = 2000
# A page that shows fewer elements than this right after loading is probably still rendering.
_MIN_REFS_AFTER_LOAD: int = 3
_LATE_QUIET_MS: int = 300
_LATE_MAX_MS: int = 2500
_STILL_LOADING: str = "the page is still loading; what is shown may be incomplete"
# Why a batch stops after a step that made a tab whose page has not answered within _POPUP_WAIT_S (item 342).
_TAB_OPENING: str = (
    "a new tab is opening and its page has not answered yet; look again with browser_snapshot, then use "
    "browser_switch_tab to work in it"
)
# What a view says while such a tab still has not answered: pressed again, what opens it would ask its site twice.
_TAB_AWAITED: str = (
    "a tab this page opened has not answered yet: look again rather than open it again; a file it brings is saved and "
    "told here"
)
# What an empty view says of a page that shows a PDF, which Chrome draws where no view reads it (item 4455).
_SHOWS_A_PDF: str = "the page shows a PDF, which no view reads: browser_read_text saves it and says where"
# How long the PDFs of a page may take together until each has come or begun to, well within its tool's time.
_SHOWN_PDFS_S: float = 20.0
_PDFS_LATE: str = "not every PDF the page shows has come: read the page's text again for the rest"
# How often an unowned page on a URL the rules forbid is reset before it is closed (item 3993).
_ORPHAN_RESET_TRIES: int = 2
_BLANK_URLS: frozenset[str] = frozenset({"about:blank", "chrome://newtab/", "chrome://new-tab-page/"})


def same_page_origin(asked: str, now: str) -> bool:
    """Whether the address ``now`` is of the origin of ``asked``, the one a call was judged on. No tab yet and a blank
    tab are one; an address with no origin (``data:``, a file) is only itself."""
    if asked in _BLANK_URLS or asked == "":
        return now in _BLANK_URLS or now == ""
    origin: SameOrigin | None = SameOrigin.of(asked)
    return asked == now if origin is None else SameOrigin.of(now) == origin


def _any_page(address: str) -> bool:
    return True


def _origin_shown(tab: Tab) -> SameOrigin | None:
    return SameOrigin.of(document_of(tab.page.main_frame) or "")


def _got_into(scripts: Collection[SameOrigin | None], tab: Tab) -> bool:
    """Whether a script of the run that ran in one of the origins ``scripts`` may have got into the page ``tab`` shows
    (item 4459): Chrome lets a script into the documents of its own origin, and in a window with a tie to another
    (:attr:`Tab.kin`) a frame may be of it, or the page the window goes on to."""
    return _origin_shown(tab) in scripts or (tab.kin and bool(scripts))


def _login_in_reach(scripts: Collection[SameOrigin | None], tab: Tab, fills_on: Callable[[str], bool]) -> bool:
    """Whether a script of the run may copy a login typed into the page ``tab`` shows, or into a frame of it that one
    may go into (``fills_on`` of its address): then none does (item 4459)."""
    return _got_into(scripts, tab) or any(
        fills_on(frame.url) and SameOrigin.of(frame.url) in scripts for frame in tab.page.frames
    )


def _tied(thread: ThreadTabs, tab: Tab) -> list[Tab]:
    """``tab`` and the tabs of its chat that may have a tie to it (:attr:`Tab.kin`)."""
    return [one for one in thread.tabs if one is tab or (one.kin and tab.kin)]


def _login_held(tab: Tab) -> LoginHeld | None:
    held: LoginHeld = LoginHeld(tab.holds_login, frozenset(tab.kept_in), frozenset(tab.filled_values))
    return held if any(held) else None


def _given(tab: Tab, address: str | None) -> frozenset[str]:
    """The values typed into ``tab`` that the origin of the document at ``address`` was given (item 4459). Dot looks for
    a copy of these there and of no other: a page that never had a value could plant words and learn, by what Dot does
    then, which of them it is."""
    return frozenset(one.value for one in tab.filled_values if one.covers(address or ""))


def _note_storage(tab: Tab, frames: Iterable[PlaywrightFrame]) -> None:
    """Note the origins of ``frames`` whose documents may write down what was typed into ``tab``
    (:attr:`Tab.kept_in`)."""
    for frame in frames:
        address: str | None = document_of(frame)
        origin: SameOrigin | None = SameOrigin.of(address or "")
        if origin is not None and _given(tab, address):
            tab.kept_in.add(origin)


async def _name_windows(tabs: Iterable[Tab]) -> None:
    """Remember the name each window of ``tabs`` has before a login is typed (:attr:`Tab.window_name`)."""
    for tab in tabs:
        if not tab.holds_login:
            tab.window_name = await window_name(tab.page)


def _hold_login(tabs: Iterable[Tab], values: Collection[HeldValue]) -> None:
    """Count what each of ``tabs`` shows, windows tied to one another, as holding a login with ``values`` (item 4459): a
    page hands what it has to any of them."""
    for tab in tabs:
        tab.holds_login = True
        tab.filled_values.update(values)
        _note_storage(tab, tab.page.frames)


def _on_later_page(tab: Tab, frame: PlaywrightFrame) -> None:
    """A page came in ``tab``, or a frame of one, while the tab may hold a login typed before (item 4459)."""
    if tab.holds_login:
        _note_storage(tab, (frame,))


def _carried(request: Request, values: Collection[str]) -> set[str]:
    """Those of ``values`` that ``request`` takes along, in its address or its body. Playwright gives the bytes of a
    body whatever wrote it: a form of either encoding, JSON, a blob, a beacon. What a page compressed or encrypted is
    not found, and a body Playwright gives none of (a stream) counts as empty: Dot looks where a value went, and a site
    that never had it would learn it by that."""
    sent: bytes = request.post_data_buffer or b""
    body: str = sent.decode("utf-8", errors="replace")
    # A form's escapes are read back too, as UTF-8 and as a page of Western European text writes them. A file has none,
    # and looking for them there takes long.
    readings: set[str] = {body, unquote_plus(body), unquote_plus(body, "cp1252")} if sent.isascii() else {body}
    return {
        value
        for value in values
        if in_address(request.url, (value,)) or any(masked(reading, (value,)) != reading for reading in readings)
    }


def _senders(request: Request) -> list[str]:
    """The addresses of all who had a hand in ``request`` (item 4459): the page its frame shows, or the one it names
    where it brings a page, and each server that passed it on. One that brings a page and names none may be anyone's,
    of no address: a step back in the history, or of a page in another window, around the one its frame shows or in
    it."""
    named: str | None = request.headers.get("referer")
    senders: list[str] = [(named if request.is_navigation_request() else sending_document(request)) or ""]
    while (before := request.redirected_from) is not None:
        senders.append(before.url)
        request = before
    return senders


def _on_sent(tab: Tab, request: Request) -> None:
    """Count the origin ``request`` goes to as given each value typed into ``tab`` that it takes there from a page which
    has it (item 4459), whatever the request is: a form, a fetch, a beacon."""
    to: SameOrigin | None = SameOrigin.of(request.url) if tab.holds_login else None
    if to is None:
        return
    had: list[frozenset[str]] = [_given(tab, address) for address in _senders(request)]
    values: frozenset[str] = frozenset.intersection(*had) - _given(tab, request.url)
    if values and (sent := _carried(request, values)):
        tab.filled_values |= {HeldValue(value, to, typed=False) for value in sent}
        _note_storage(tab, tab.page.frames)


async def _note_first_page(tab: Tab) -> None:
    """:func:`_on_sent` for what brought the window ``tab`` its first page: Playwright tells of a window once that one
    answers."""
    with contextlib.suppress(PlaywrightError):  # the window is gone
        for request in await tab.page.requests() if tab.holds_login else ():
            if request.is_navigation_request():
                _on_sent(tab, request)


def _has_copy(stored: JsonValue, values: Collection[str]) -> bool:
    return masked_json(stored, ((values, MASK),)) != stored


def _no_login_yet(thread: ThreadTabs) -> str:
    tabs: str = "tab" if len(thread.tabs) == 1 else f"{len(thread.tabs)} tabs"
    address: str = truncate_middle(thread.tabs[thread.active].page.url, _SHOWN_URL_CHARS)
    return _NO_LOGIN_YET.format(tabs=tabs, address=address)


def _login_shown(tab: Tab, number: int) -> BrowserError:
    address: str = truncate_middle(tab.page.url, _SHOWN_URL_CHARS)
    return BrowserError(_LOGIN_SHOWN.format(tab=number, address=address), {"url": tab.page.url, "tab": number})


def _require_asked_page(url: str, asked_page: Callable[[str], bool]) -> None:
    if not asked_page(url):
        raise BrowserError(
            "the script was not run: the tab is on another site than when this call was asked for; look at the page "
            "and call again",
            {"url": url},
        )


_TAB_MARK_BYTES: int = 6
# How long Chrome is given to list its tabs for the error of a new tab it did not hand over (item 1002).
_ASK_TABS_S: float = 2.0
# What the address of a new tab of Dot's begins with (its mark follows), and what a page that has no address yet
# is reported with.
_TAB_MARK: str = "about:blank#dot-"
_NEVER_LANDED: frozenset[str] = frozenset({"", ":"})
_NO_ADDRESS_YET: frozenset[str] = _NEVER_LANDED | {"about:blank"}
# Dot's own Chrome at this zoom draws a page at the size it was given, which the page need not be asked for (item 358).
_UNZOOMED: int = 100
# The height of a tab given a width alone (``browser_viewport``, item 746): a phone's, 390 by 844 being an iPhone's.
_PHONE_HEIGHT: int = 844
# A scroll with no distance moves by this share of the page area the model sees.
_SCROLL_SHARE: float = 0.8
# How long input from the screen waits for a step of the run that is under way when the owner took it over (item 470),
# how long the page is given to measure itself and take a batch of it, and to let go of a button it left down (item
# 479): a page that does not answer holds nothing up longer.
_INPUT_WAIT_S: float = 2.0
_INPUT_DO_S: float = 3.0
_LET_GO_S: float = 1.0
# How long after the owner pressed something with a modifier a tab that comes up with no opener is taken for theirs.
_PRESSED_OPEN_S: float = 3.0

_LAUNCH_ERROR_CHARS: int = 900
# How long a Chrome that was just started may take to draw before it is used all the same (:func:`draws_within`).
_FIRST_FRAME_S: float = 30.0
# How long putting the payment guard into a tab just taken in may take before it is left to the next script
# (item 4050): a page with a question up does not answer, and adoption does not wait on it.
_GUARD_PUT_TIMEOUT_S: float = 2.0
# The address Chrome asks of every page to find out which extensions are installed: refused, and not worth a log line.
_CHROME_PROBE: str = "chrome-extension://invalid/"
# A page that answered with a bot wall gets this long to pass its own check (a challenge page reloads itself) before
# it is read as it stands: 202 is DuckDuckGo's check, the others are the usual walls.
_CHALLENGE_STATUS: frozenset[int] = frozenset({202, 403, 429, 503, 999})
_CHALLENGE_WAIT_MS: int = 8000
# A Cloudflare challenge page whose widget was pressed loads the real page this long after, at most.
_CHALLENGE_GO_ON_S: float = 15.0
_CHALLENGE_GO_ON_POLL_S: float = 0.2
_DRIVER_LOST: str = "Connection closed while reading from the driver"
# What a step says when the Chrome of the user went away since Dot connected to it, and what the owner is told on the
# Mac when Dot connects to it again (item 341).
CHROME_RESTARTED: str = "Chrome was closed or restarted"
# How long after the last tab of a thread closed that Chrome's loss still counts as what closed it (item 1297).
_LOSS_WINDOW_S: float = 5.0
TABS_LOST: str = "Chrome was closed or crashed; your tabs and refs are gone; open the page again"
RECONNECT_NOTICE: str = "Chrome was closed or restarted: click Allow in Chrome so that Dot can go on."
# The URL rules on every request of Dot's own Chrome (item 135, measured 2026-10-15 with Playwright 1.63 and Chrome
# 155): a route on the context sees the first request of every page, popups included, each resource a page loads and
# the fetches of a service worker, on the address as Chrome read it; what it does not see is the hops of a redirect
# (Chrome follows them before it asks), so each tab is asked about those through a Fetch session of its own
# (:meth:`BrowserSession._guard_hops`). The owner's Chrome (attach mode) gets neither: its tabs are the owner's.
_EVERY_URL: re.Pattern[str] = re.compile(".*")
# The second way to a control whose click did nothing (item 781): the sequence a pointer sends, so a page that
# listens for pointerdown or mousedown sees it, and the click at the end. It runs on the element itself, so an overlay
# that took the click by its coordinates does not stand in its way.
_PRESS_SCRIPT: str = """(el) => {
  el.scrollIntoView({block: 'center', inline: 'center'});
  const init = {bubbles: true, cancelable: true, view: window};
  for (const type of ['pointerover', 'pointerdown', 'pointerup', 'mouseover', 'mousedown', 'mouseup', 'click']) {
    const Kind = type.startsWith('pointer') ? PointerEvent : MouseEvent;
    el.dispatchEvent(new Kind(type, init));
  }
  return true;
}"""
_PRESS_S: float = 30.0
# Playwright's block of service workers replaces ``register`` on the one object a page calls it on. A worker answers for
# every page of its site, a sign-in page too, so the method behind it goes from every document before a script of it
# runs, frames and new windows too (item 4459).
_NO_SERVICE_WORKER: str = """if (self.ServiceWorkerContainer)
  Object.defineProperty(ServiceWorkerContainer.prototype, 'register', { value: async () => undefined });"""
# What a web tool's page may request before its address is looked at for the public internet (item 1319): only the
# schemes that reach a server; data:, blob: and the rest carry no address to judge. The look at a host's addresses
# is kept this long, and given this long to be made.
_NOT_PUBLIC_MESSAGE: str = (
    "the page is on a private or local network address; the web tools only reach the public internet "
    "(web.allow_private_hosts)"
)
_NETWORK_SCHEMES: frozenset[str] = frozenset({"http", "https", "ws", "wss", "ftp"})
_PUBLIC_HOST_TTL_S: float = 30.0
_PUBLIC_LOOK_TIMEOUT_S: float = 5.0
_FETCH_PATTERNS: list[dict[str, str]] = [{"urlPattern": "*", "requestStage": "Request"}]
_DOCUMENT_RESOURCE: str = "Document"
# What Dot asks Chrome about a frame that sent a form (item 4111): its documents alone.
_FETCH_DOCUMENTS: list[dict[str, str]] = [{**_FETCH_PATTERNS[0], "resourceType": _DOCUMENT_RESOURCE}]
# The navigations that ask for a page the tab showed before, as Chrome names them (item 4111): one that was the answer
# of a form sends the form again. The headers of a form's request say what it sends.
_ASKED_AGAIN: frozenset[str] = frozenset(
    {"reload", "reloadBypassingCache", "restore", "restoreWithPost", "historyDifferentDocument"}
)
_FORM_HEADERS: frozenset[str] = frozenset({"content-type", "content-length", "origin"})
_BLOCKED_BY_CLIENT: str = "ERR_BLOCKED_BY_CLIENT"
_ABORT_REASON: str = "blockedbyclient"
_FAIL_REASON: str = "BlockedByClient"
# What Chrome answers to a verdict for a request the page cancelled or finished while the verdict was being made.
_REQUEST_GONE: str = "Invalid InterceptionId"
_FORBIDDEN_MESSAGE: str = "this URL may not be opened"
# Chrome's own error page, which a tab shows where a page failed to load or a request of it was refused.
_ERROR_PAGE: str = "chrome-error://"
_LOAD_FAILED_NOTE: str = "the page failed to load (Chrome error page)"
# What the tab says of itself when the owner took the run over after a script of the run ran in the chat (item 554),
# and whose page no such script could get into (item 4459).
_SCRIPTED_NOTE: str = (
    "a script of this run ran in this chat's tabs and could have copied what is typed there: when the user took over, "
    "the other tabs were closed and this page was opened again"
)
_SCRIPTED_ELSEWHERE_NOTE: str = (
    "a script of this run ran in this chat's tabs, on other sites than this page's: when the user took over, the other "
    "tabs were closed, and this page was left as it was"
)
# How long after an Allow nobody clicked the Chrome of the user is not asked again (item 699): a run of a schedule
# that fires with nobody there waited attach_timeout_s at each of its browser calls, nine minutes in one run.
UNANSWERED_HOLD_S: float = 300.0
# What ended a wait for a text that a dialog interrupted (item 698).
_DIALOG_OPENED: str = "a dialog opened in front of the page"
# A wait for a text ends early once the page stands still (item 774): no change of its documents for _TEXT_STILL_S, no
# navigation, no request started or under way and no WebSocket open, once the wait has gone on for _TEXT_STILL_AFTER_S.
# Over 30 days of the owner's runs 64 waits saw their text, half of them within 0.4 s and 60 within 5 s, while 42 that
# did not lasted their whole time, 20 s at the median: a guess of a thank-you text after a form that had not gone. The
# page is looked at every _TEXT_SLICE_S.
_TEXT_STILL_S: float = 3.0
_TEXT_STILL_AFTER_S: float = 5.0
_TEXT_SLICE_S: float = 0.5
# How often a page is looked at while the sleep of a code waits for it to stand still (item 4092).
_PAGE_LOOK_S: float = 0.15
# Why a chat's tabs were made new before a login was filled (item 697).
_FRESH_FOR_LOGIN_NOTE: str = (
    "a script of this run could copy what is typed in this page: before the login, Dot closed the chat's tabs and "
    "opened it again in a new tab"
)
# Why no login goes into a page a script of the run gets into (item 4459), told before anything is closed or loaded.
_NO_LOGIN_YET: str = (
    "the login was not filled, and nothing was closed or loaded: a script of this run ran in this page, on its site or "
    "in a window tied to it, and could copy what is typed here. A login goes only into a page no script can get into. "
    "With reopen true, Dot closes the chat's {tabs} and loads {address} again in a new tab, for you to fill there. An "
    "address that works only once, as a bank's sign-in may, does not load again: the sign-in is then started anew in "
    "that tab, with no script on the site before the fill"
)
# Why a script does not run where it could get at a login Dot typed (item 4459), and what goes on without signing out.
_LOGIN_SHOWN: str = (
    "scripts stay off in tab {tab}, which a login was filled into or which opened from such a tab, and in every page "
    "that could get into it: what it shows since ({address}) may hold the login. Once the site has signed in, open an "
    "address of the site in that tab with browser_open: the session holds, and scripts run there. Until then leave the "
    "tab as it is, use the other browser tools there, and run scripts in a tab on another site. Do not close the tab "
    "for a script, which may sign the user out"
)
_LOGIN_KEPT: str = (
    "scripts stay off on this site in tab {tab}: the tab keeps a copy of what was filled into it where a page of the "
    "site reads it (its storage, a field), or Dot could not tell. Use the other browser tools there. Where the session "
    "holds in a new tab too, open the page with browser_new_tab and run the script in that one"
)
# What a tab says of itself once Dot left the page that followed a login for the address of a file.
_LEFT_FOR_FILE_NOTE: str = (
    "the address was a file, so this tab is blank now: it left the page that followed the login first. The session "
    "holds: open the page you need by its address"
)
# The title a tab list gives a tab on a URL the rules forbid, which is not read (item 554).
_UNREAD_TITLE: str = "(not read: a URL that may not be opened; switching to the tab resets it)"
# The longest address a note on a tab carries.
_SHOWN_URL_CHARS: int = 300
# The schemes of a frame's address that the URL rules judge: the others (about:, data:, blob:, an extension's, Chrome's
# error page) reach no server, or are not a site's.
_WEB_SCHEMES: frozenset[str] = frozenset({"http", "https"})
# A request a page sends whose address carries a password or a one-time code, from the password manager (item 493) or
# Dot's vault (item 621): an address is written into Chrome's history and Dot's log, and shortened where it is long.
_CARRIES_SECRET: str = (
    "its address would carry a password or a code that Dot filled in from your password manager or vault"
)
# How long after it went in a one-time code is kept out of addresses: it opens nothing past its few minutes.
_CODE_HELD_S: float = 300.0
# The parts of a login whose value is masked in what the tools of the chat give back (item 621).
_MASKED_PARTS: frozenset[VaultFieldKind] = frozenset({"username", "password", "otp"})
# The parts that no request a page sends may carry in its address, and those of them that are kept out for a few
# minutes only.
_KEPT_OUT_OF_ADDRESSES: frozenset[VaultFieldKind] = frozenset({"password", "otp"})
_KEPT_OUT_FOR_A_WHILE: frozenset[VaultFieldKind] = frozenset({"otp"})
# The parts whose value a field of a later document is marked for holding (``remark_held``): the secret ones.
_REMARKED_PARTS: frozenset[VaultFieldKind] = frozenset({"password", "otp"})
# Chrome exits by itself a few seconds after the driver that started it died.
_CHROME_EXIT_WAIT_S: float = 10.0
_CHROME_EXIT_POLL_S: float = 0.2
# How long Dot's browser waits, after the window of a check ended, for the owner to give the Mac back (item 4080).
_GIVEN_BACK_WAIT_S: float = 120.0
# How often Dot's own Chrome looks whether another Dot process asks for its profile (item 1198), and how long a start
# waits for that process to let go of it: it looks each second, and closing its Chrome takes a few more.
_HANDOVER_POLL_S: float = 1.0
_HANDOVER_WAIT_S: float = 20.0


def _ms(seconds: float) -> int:
    return int(seconds * 1000)


async def _refuse_request(route: Route) -> None:
    """The route of a page Dot draws for a picture: nothing it asks for is fetched."""
    await route.abort(_ABORT_REASON)


def driver_lost(error: BaseException) -> bool:
    """Whether ``error`` says that the Playwright driver process died. Playwright raises that as a plain ``Exception``
    (playwright/_impl/_transport.py), so the type and the message together identify it."""
    return type(error) is Exception and _DRIVER_LOST in str(error)


def browser_gone(error: Exception) -> bool:
    """Whether ``error`` is Playwright reporting that its target or its driver is gone."""
    return isinstance(error, PlaywrightError) or driver_lost(error)


PopupFate = Literal["closed", "gone"]


def popup_fate(error: Exception, closed: bool) -> PopupFate | None:
    """What became of a popup Dot could not adopt (item 57): it closed itself before Dot finished registering it
    ("closed": a sign-in callback that redirects and closes, the common case), the browser is gone ("gone"), or neither,
    so the error is a bug and is raised."""
    if closed:
        return "closed"
    if browser_gone(error):
        return "gone"
    return None


def closed_popup_note(url: str) -> str:
    """The note the opener carries when a popup it opened closed itself before the model could see it. One opened only
    for a download never had an address."""
    where: str = "" if url in _NEVER_LANDED else f" ({short_address(url, _SHOWN_URL_CHARS)})"
    return f"a tab opened and closed itself{where}; there is no tab to switch to"


def closed_tab_stop(url: str) -> str:
    """Why a batch stopped when the tab it worked in closed: the page did that, and the thread's current tab follows."""
    return (
        f"the tab was closed by the page (it was at {short_address(url, _SHOWN_URL_CHARS)}); "
        "the tab now current is shown below"
    )


_CLOSED_STEP_DETAIL: str = "the page closed under this step"


def connection_broke(error: Exception) -> BrowserError:
    return BrowserError(
        "the connection to the browser broke; it restarts on the next call, so repeat the step",
        {"error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)},
    )


@dataclass(frozen=True, slots=True)
class _Watch:
    """What a step could change besides the page content: the URL, the tab set, with the tabs on their way to it, and
    interrupting events."""

    url: str
    tabs: int
    opening: int
    events: int
    closed: bool


@dataclass(frozen=True, slots=True)
class _Opened:
    """A browser context that was just opened, and the pages in it that are Dot's to reuse (a fresh Chrome starts with
    one blank tab; the open Chrome of the user has none that Dot may take)."""

    context: BrowserContext
    spare_pages: tuple[Page, ...]


@dataclass(frozen=True, slots=True)
class _Paused:
    """A request Chrome holds for an answer (``Fetch.requestPaused``): its id, the address as Chrome read it, and what
    it is for; a navigation of a frame loads a document."""

    request_id: str
    url: str
    resource_type: str
    frame_id: str
    method: str
    headers: tuple[tuple[str, str], ...]
    # The navigation a document's request is of, as ``Page.frameStartedNavigating`` names it (``loaderId``).
    loader_id: str

    @property
    def navigation(self) -> bool:
        return self.resource_type == _DOCUMENT_RESOURCE

    def by_address(self) -> dict[str, object]:
        """What makes Chrome ask for the page by its address, with nothing of the form it was the answer of."""
        kept: list[dict[str, str]] = [
            {"name": name, "value": value} for name, value in self.headers if name.lower() not in _FORM_HEADERS
        ]
        return {"method": "GET", "postData": "", "headers": kept}


def paused_request(event: Mapping[str, object]) -> _Paused | None:
    """The request a ``Fetch.requestPaused`` event holds, ``None`` when the event lacks what an answer needs."""
    request_id: object = event.get("requestId")
    request: object = event.get("request")
    resource_type: object = event.get("resourceType")
    frame_id: object = event.get("frameId")
    if not isinstance(request_id, str) or not isinstance(request, Mapping):
        return None
    url: object = request.get("url")
    if not isinstance(url, str):
        return None
    method: object = request.get("method")
    headers: object = request.get("headers")
    loader_id: object = event.get("networkId")
    return _Paused(
        request_id=request_id,
        url=url,
        resource_type=resource_type if isinstance(resource_type, str) else "",
        frame_id=frame_id if isinstance(frame_id, str) else "",
        method=method if isinstance(method, str) else "",
        headers=tuple((str(name), str(value)) for name, value in headers.items())
        if isinstance(headers, Mapping)
        else (),
        loader_id=loader_id if isinstance(loader_id, str) else "",
    )


def main_frame_id(tree: Mapping[str, object]) -> str | None:
    """The id of the main frame in what ``Page.getFrameTree`` answered, ``None`` when it is not there."""
    frame_tree: object = tree.get("frameTree")
    if not isinstance(frame_tree, Mapping):
        return None
    frame: object = frame_tree.get("frame")
    if not isinstance(frame, Mapping):
        return None
    identifier: object = frame.get("id")
    return identifier if isinstance(identifier, str) else None


async def _ask_for_navigations(cdp: CDPSession) -> None:
    """Have ``cdp`` tell of the navigations of its frame; one whose frame is gone meanwhile has none to tell of."""
    with contextlib.suppress(PlaywrightError):
        await cdp.send("Page.enable")


def main_page_of(request: Request) -> Page | None:
    """The page whose main frame ``request`` navigates; ``None`` for any other request: a resource, a frame inside the
    page, a service worker's (which has no frame), or the first request of a popup, whose frame Playwright does not
    know yet."""
    if not request.is_navigation_request():
        return None
    try:
        frame: PlaywrightFrame = request.frame
    except PlaywrightError:
        return None
    page: Page = frame.page
    return page if frame == page.main_frame else None


def sending_document(request: Request) -> str | None:
    """The address of the document that sent ``request``: the one its frame shows now (:func:`document_of`). ``None``
    when none can be named: a request of no frame (a service worker's), the first request of a popup, whose frame
    Playwright does not know yet, a blank main frame. What the guard does by a value filled into a page it does to the
    requests of the documents of the origin the value was typed into, in the tab it was typed into, and to no other
    (:meth:`BrowserSession._judge`)."""
    try:
        frame: PlaywrightFrame = request.frame
    except PlaywrightError:
        return None
    return document_of(frame)


def steered(request: Request) -> bool:
    """Whether the frame ``request`` comes from lies in a page of another site (item 4459), which can send it through a
    list of addresses and see which of them Chrome refused."""
    try:
        frame: PlaywrightFrame = request.frame
    except PlaywrightError:
        return False
    own: SameOrigin | None = SameOrigin.of(document_of(frame) or "")
    while (outer := frame.parent_frame) is not None:
        around: SameOrigin | None = SameOrigin.of(document_of(outer) or "")
        if own is None or around is None or around.site != own.site:
            return True
        frame = outer
    return False


def sending_tab(request: Request) -> Page | None:
    """The page whose frame sent ``request``; ``None`` when no frame can be named (:func:`sending_document`). The guard
    holds a request to a value only when the page it comes from is a tab the value was typed into
    (:meth:`BrowserSession._kept_out_of`)."""
    try:
        frame: PlaywrightFrame = request.frame
    except PlaywrightError:
        return None
    return frame.page


def values_to_keep(
    values: Mapping[str, Mapping[str, float]], filled: frozenset[str], now: float
) -> dict[str, dict[str, float]]:
    """The values filled into each chat's pages that its results still mask at ``now`` (item 3829): those whose time has
    not run out, and all of a chat that is among ``filled``, which has a tab open that a login was filled into."""
    kept: dict[str, dict[str, float]] = {
        thread_id: {value: until for value, until in held.items() if until > now or thread_id in filled}
        for thread_id, held in values.items()
    }
    return {thread_id: held for thread_id, held in kept.items() if held}


def threads_in_use(threads: Mapping[str, ThreadTabs], kept: frozenset[str]) -> list[str]:
    """The chats whose tabs a switch of the browser would close under them: one in the middle of a step, and one whose
    run is at work between two of its calls (``kept``, item 305), which would find its pages gone."""
    return [thread_id for thread_id, thread in threads.items() if thread.lock.locked() or thread_id in kept]


def threads_to_release(threads: Mapping[str, ThreadTabs], cutoff: float, now: float, kept: frozenset[str]) -> list[str]:
    """The chats whose tabs the idle reaper releases: unused since ``cutoff``, or, for a chat whose ended run kept its
    tab for the owner, once that time (:attr:`ThreadTabs.release_at`) is past at ``now``, however long ago it was
    used; and not in use now, unless a run of the chat is at work (``kept``): a run that waits for an answer or for a
    long command finds its pages as it left them."""
    return [
        thread_id
        for thread_id, thread in threads.items()
        if (0 < thread.release_at <= now if thread.release_at else thread.last_used < cutoff)
        and not thread.lock.locked()
        and thread_id not in kept
    ]


def idle_background_tabs(thread: ThreadTabs, cutoff: float) -> list[Tab]:
    """The tabs of ``thread`` that are not its current one and that no call has had current since ``cutoff``: the
    pages a run went on from (item 696). Only the thread's own tabs are looked at, so a chat never closes a tab of
    another chat, or of the owner."""
    return [tab for index, tab in enumerate(thread.tabs) if index != thread.active and tab.last_used < cutoff]


type ReportedPage = Literal["blank", "new tab of Dot's", "at an address"]


def reported_kind(url: str) -> ReportedPage:
    """What kind of page Playwright reported, by its address when it was reported: blank (which the tab waited for
    is too, until its address commits), one of the new tabs Dot marks, or a page at an address. The address itself
    is not kept: in the owner's Chrome it may be of a tab the owner opened, with whatever its query carries."""
    if url.startswith(_TAB_MARK):
        return "new tab of Dot's"
    return "blank" if url in _NO_ADDRESS_YET else "at an address"


def reported_meanwhile(kinds: Sequence[ReportedPage]) -> str:
    """What Playwright reported while a tab that was not handed over was waited for: no page at all, or how many of
    which kind (:func:`reported_kind`). The tab itself may be among them: one reported and not matched in time (its
    id not told) shows here, where one never reported does not."""
    if not kinds:
        return "Playwright reported no page meanwhile"
    counted: Counter[ReportedPage] = Counter(kinds)
    parts: str = ", ".join(f"{count} {kind}" for kind, count in sorted(counted.items()))
    return f"Playwright reported {len(kinds)} page{'s' if len(kinds) != 1 else ''} meanwhile: {parts}"


async def _what_chrome_made(cdp: CDPSession, made: str | None) -> str:
    """What Chrome says of the tab ``made`` that it did not hand over (:func:`unhanded_tab`), for the error of the step.
    Chrome is given :data:`_ASK_TABS_S` to answer: a Chrome that cannot list its tabs either says why it made none."""
    if made is None:
        return "Chrome's answer to Target.createTarget named no tab"
    try:
        async with asyncio.timeout(_ASK_TABS_S):
            answer: dict[str, object] = await cdp.send("Target.getTargets")
    except TimeoutError:
        return f"Chrome did not list its tabs within {_ASK_TABS_S:g} s either"
    except PlaywrightError as error:
        return f"Chrome could not list its tabs: {truncate_middle(str(error), _LAUNCH_ERROR_CHARS)}"
    if not chrome_lists(made, answer):
        return unhanded_tab(made, answer)
    return f"{unhanded_tab(made, answer)}; {await _window_of(cdp, made)}"


async def _window_of(cdp: CDPSession, made: str) -> str:
    """Whether Chrome names the window of the tab ``made`` within :data:`_ASK_TABS_S` (item 1160). It is the first
    thing Playwright asks of a new tab, and it reports no tab before every such question is answered: the record of
    2026-11-13 showed a tab Chrome had made, at its address and with Playwright attached, that was never reported,
    so what is left to learn is which of Playwright's questions Chrome did not answer. This one is the browser's
    own; the others are the page's."""
    try:
        async with asyncio.timeout(_ASK_TABS_S):
            answer: dict[str, object] = await cdp.send("Browser.getWindowForTarget", {"targetId": made})
    except TimeoutError:
        return f"Chrome did not name the tab's window within {_ASK_TABS_S:g} s"
    except PlaywrightError as error:
        return f"Chrome could not name the tab's window: {truncate_middle(str(error), _LAUNCH_ERROR_CHARS)}"
    return "Chrome names the tab's window" if "windowId" in answer else "Chrome's answer names no window for the tab"


def _none_unattended(thread_id: str) -> bool:
    """No chat is taken for one whose run nobody watches, unless the pool says so (:meth:`BrowserSession.watch_for`)."""
    return False


def no_runs_at_work() -> frozenset[str]:
    """The chats a session works for when no run does (``dotx browser``): none, so every idle chat is released."""
    return frozenset()


def _within(frame: PlaywrightFrame, frames: Sequence[PlaywrightFrame]) -> bool:
    """Whether ``frame`` is one of ``frames`` or lies inside one of them."""
    current: PlaywrightFrame | None = frame
    while current is not None:
        if current in frames:
            return True
        current = current.parent_frame
    return False


def _judged_in_frame(url: str) -> bool:
    """Whether the URL rules judge a frame at ``url``: an address of the web, or one that cannot be read as any. The
    other schemes (``about:``, ``data:``, ``blob:``, an extension's, Chrome's error page) reach no server of the web."""
    try:
        return urlsplit(url).scheme in _WEB_SCHEMES
    except ValueError:
        return True


def blocked_by_rules(error: BrowserError) -> bool:
    """Whether a navigation failed because a request of it was refused by the URL rules: Chrome reports an aborted or
    failed request as ``net::ERR_BLOCKED_BY_CLIENT``."""
    return _BLOCKED_BY_CLIENT in str(error)


@dataclass(frozen=True, slots=True)
class _Refusal:
    """A navigation of a page's main frame that the URL rules refused, for the error of the call that ran into it: the
    page shows Chrome's error page, which says nothing of why."""

    url: str
    reason: str
    # What the error says, when the refusal is not the URL rules' own: a request to a non-public address for a web tool
    # says what the later check says (item 1319).
    message: str = ""


@dataclass(frozen=True, slots=True)
class _Capture:
    lines: tuple[SnapshotLine, ...]
    rendered: str
    refs: int
    offscreen: int
    overlay: str
    overlays: int
    # Says that the page was read only in part (item 743); empty for a whole read.
    partial: str = ""
    unread: tuple[str, ...] = ()  # drawn frames left unread beside one that never rests (item 4265)


def _unread_notes(
    mode: Literal["full", "delta"], unread: tuple[str, ...], rendered: tuple[str, ...]
) -> tuple[str, ...]:
    """The unread-frame lines a view shows (item 4265): full always, a change view only when new."""
    return unread if mode == "full" or unread != rendered else ()


# How much of what a script's page sent its value says (item 741).
_SENT_LINES: int = 10
_SENT_CHARS: int = 200
# How long a step that should change the page is watched for a change after it (item 739), and how often: only a
# step that changed nothing waits that long.
_EFFECT_WAIT_S: float = 0.5
_EFFECT_POLL_S: float = 0.1
# The steps that are meant to change the page: a click, or Enter, which sends a form.
_MOVING_ACTIONS: frozenset[str] = frozenset({"click", "double_click", "click_at", "drag_at"})
# What the report of a step that left the page as it was says (item 739): what was seen, then what to try.
_UNCHANGED_FACTS: str = f"{PAGE_UNCHANGED} (no new content, request, address or keyboard focus)"
_UNCHANGED_ADVICE: str = (
    ". Something in front may have taken the click, or the control may wait for another event: "
    "look at the page, close what is in front, or reach the element with browser_eval and its ref"
)
# How long a step waits for what it was expected to show (item 1145), the default of a wait for a text, and how long
# the steps of one batch may wait together: the waits must not carry a batch past its tool's time, which would lose
# the reports of the steps that went out. A wait ends early once the page has stood still for _TEXT_STILL_S.
_EXPECT_WAIT_S: float = 10.0
_EXPECT_BATCH_S: float = 20.0
_URL_POLL_S: float = 0.1
_EXPECTED_TEXT: str = "the expected text shows"
_EXPECTED_URL: str = "the address holds the expected part"
_LOOK_AGAIN: str = "look again with browser_wait_text or browser_snapshot"
# What a look inside one slice of a wait ended with, and the look itself, given the slice in milliseconds and whether
# a dialog that opens ends it.
type _Look = Callable[[int, bool], Awaitable[TextWaitEnd]]


# What a step's page sent to its own site besides reads (item 1158). A step waits this long for the server's answer
# before it says that none has come, and the steps of one batch this long together; its line names this many.
_SENT_WAIT_S: float = 5.0
_SENT_BATCH_S: float = 10.0
# What a step waits at least, whatever its batch has left: an answer that is there already takes a round trip to
# read, and a wait of nothing called it not answered.
_SENT_FLOOR_S: float = 0.25
# How long the page of a step that failed is given to take a turn before what it sent is read: a page that left or
# froze under the step, which is why it failed, is not waited for as long as a step is.
_FAILED_TURN_S: float = 1.5
_SENT_SHOWN: int = 3
_SENT_KEPT: int = 20
# The line of a press on a form's own button after which nothing left the page. It says what was seen and for how
# long Dot looked, not that the press failed: a page that keeps its work in itself sends nothing either, and shows
# what it took.
_SENT_NOTHING: str = (
    f"its form sent nothing to the site within {_EFFECT_WAIT_S:g} s (no request, the same address): the page below "
    "shows whether it took the press"
)


@dataclass(frozen=True, slots=True)
class Sent:
    """One request other than a read that a step's page sent to its own site: its method, where it went (no query),
    and what the server answered: a status, ``None`` while none has come, or why the request failed."""

    method: str
    where: str
    status: int | None
    failed: str


def sent_words(sent: Sequence[Sent]) -> str:
    """What a step's line says its page sent (item 1158): each request with the server's answer, the first
    :data:`_SENT_SHOWN` of them; empty when it sent none."""
    if not sent:
        return ""

    def answer(one: Sent) -> str:
        if one.failed:
            return f"failed ({one.failed})"
        return "no answer yet" if one.status is None else str(one.status)

    shown: list[str] = [f"{one.method} {one.where} → {answer(one)}" for one in sent[:_SENT_SHOWN]]
    more: str = f" and {len(sent) - _SENT_SHOWN} more" if len(sent) > _SENT_SHOWN else ""
    return "its page sent " + "; ".join(shown) + more


def form_sent_nothing(*, asked: bool, elsewhere: bool, moved_on: bool, told: bool) -> bool:
    """Whether a press on a form's own button is said to have sent nothing to the site (item 1158). Not when the
    page asked its site or anyone for anything (``asked``); not when the form may have gone another way
    (``elsewhere``: a socket the page holds open, or a tab the press opened that is still on its way, where a form
    sent to a new tab goes out); not when the batch has other news of the press (``moved_on``: a new address, tab or
    dialog); and not when the step's line says already that the page did not change (``told``), which says it."""
    return not (asked or elsewhere or moved_on or told)


def told_of_unsent_forms(report: StepReport, unsent: int) -> StepReport:
    """``report`` of a step during which ``unsent`` forms were held back because nobody heard whether they were sent
    anew (item 4156): none of its checks says verified, since the page it shows is not the form's answer."""
    if unsent <= 0:
        return report
    held: OutcomeCheck = OutcomeCheck(
        condition="the form reached the site",
        status="uncertain",
        evidence="it is like one sent before, so its page was asked for by its address, without the form",
        reason="no answer told of it here is the form's: look whether it went through before sending it again",
    )
    return report.model_copy(
        update={"checks": (*(check for check in report.checks if check.status != "verified"), held)}
    )


def unanswered(sent: Sequence[Sent]) -> Sent | None:
    """The first request of a step that the server has not answered and that did not fail, if there is one."""
    return next((one for one in sent if one.status is None and not one.failed), None)


@dataclass(frozen=True, slots=True)
class _Waits:
    """How long the steps of one batch may still wait together: for what they were expected to show, and for the
    answers to what they sent."""

    expected: float
    sent: float


@dataclass(frozen=True, slots=True)
class _Sights:
    """What a step named to expect, as it can be looked for after the step (item 1164): the words and the part of
    the address that can tell what the step did (``None``: not named, or not able to), and why each one that cannot
    is left out."""

    text: str | None
    url: str | None
    left_out: tuple[str, ...]

    def any(self) -> bool:
        return self.text is not None or self.url is not None


@dataclass(frozen=True, slots=True)
class _Went:
    """A step of a batch as it went out (:meth:`BrowserSession._run_one`): what was watched of the page before it,
    its pulse and whether the page was changing by itself, the requests counted before it, what the step reported,
    when it went and what it named to expect."""

    before: _Watch
    pulse: Pulse | None
    busy: bool
    requests: int
    result: StepResult
    went_at: float
    named: _Sights


@dataclass(frozen=True, slots=True)
class _CheckTries:
    """The tries in a row that left a check of a site standing for a chat (items 4071, 4080): how many, whether the
    last one handed back a picture to solve, and whether the whole page was the check (a challenge page)."""

    failures: int
    asked: bool
    whole_page: bool


_NO_TRIES: _CheckTries = _CheckTries(failures=0, asked=False, whole_page=False)


# The check a step that went out takes when looking at the page after it failed (a review of 2026-11-19).
_AFTER_STEP: str = "what the page showed after the step"


def _sent_unobserved(index: int, step: Step, own: tuple[OutcomeCheck, ...], error: BrowserError) -> StepReport:
    """The report of step ``index``, which went out, when looking at the page after it failed with ``error``: done
    and sent, with the checks it made of itself (``own``) and one uncertain check that says what was not looked at."""
    unseen: OutcomeCheck = OutcomeCheck(
        condition=_AFTER_STEP,
        status="uncertain",
        evidence=f"looking at the page after the step failed: {error.message}",
        reason="read the page again (browser_snapshot) before going on, and do not send the step again",
    )
    return StepReport(
        index=index,
        description=describe_step(step),
        outcome="done",
        detail=f"sent; looking at the page after it failed ({error.message})",
        dispatched="sent",
        checks=(*own, unseen),
    )


def _unobserved_stop(index: int) -> str:
    """Why a batch stops after step ``index``, which went out and whose page could not be looked at after it."""
    return (
        f"step {index} was sent, and looking at the page after it failed: do not send it again; read the page "
        "(browser_snapshot) before going on"
    )


@dataclass(frozen=True, slots=True)
class _StepMade:
    """What running one step of a batch came to: its report, why the batch stops after it (``None``: it goes on),
    whether a check of its own is not verified, the waits the batch has left, and whether nothing of what the step
    named to expect could be looked for (item 1164), which stops a batch that has steps after it."""

    report: StepReport
    stopped: str | None
    unverified: bool
    left: _Waits
    unjudged: bool = False


def _not_done(
    index: int, step: Step, outcome: Literal["failed", "skipped"], detail: str, dispatched: Dispatch
) -> StepReport:
    """The report of a step that failed or was skipped."""
    return StepReport(
        index=index, description=describe_step(step), outcome=outcome, detail=detail, dispatched=dispatched
    )


class _Sends:
    """Hears, while a step runs, the requests other than reads that its page sends to its own site (item 1158)."""

    def __init__(self, page: Page) -> None:
        self._page: Page = page
        self._site: str = page.url
        self._requests: list[Request] = []
        self._hearing: bool = False

    def start(self) -> None:
        self._page.on("request", self._heard)
        self._hearing = True

    def stop(self) -> None:
        """Hear no more; what was heard is kept. Stopping twice is stopping once."""
        if self._hearing:
            self._hearing = False
            self._page.remove_listener("request", self._heard)

    def _heard(self, request: Request) -> None:
        if len(self._requests) < _SENT_KEPT and sent_to_its_site(self._site, request):
            self._requests.append(request)

    def heard(self) -> bool:
        return bool(self._requests)

    async def answers(self, timeout_s: float, named: Callable[[str], str]) -> tuple[Sent, ...]:
        """Each request heard so far with the server's answer, waited for ``timeout_s`` at most together; ``named``
        writes an address as the chat may read it."""
        asking: list[asyncio.Task[Response | None]] = [
            asyncio.ensure_future(request.response()) for request in self._requests
        ]
        try:
            if asking:
                await asyncio.wait(asking, timeout=max(0.0, timeout_s))
        finally:
            # An answer still waited for is given up, also when the run is stopped during the wait.
            for pending in asking:
                if not pending.done():
                    pending.cancel()
        sent: list[Sent] = []
        for request, answer in zip(self._requests, asking, strict=True):
            parts = urlsplit(request.url)
            where: str = named(urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")))[:_SENT_CHARS]
            status: int | None = None
            failed: str = ""
            if not answer.done():
                pass
            elif answer.cancelled() or answer.exception() is not None:
                failed = "the page went away"
            else:
                response: Response | None = answer.result()
                if response is None:
                    failed = truncate_middle(request.failure or "the request failed", _SENT_CHARS)
                else:
                    status = response.status
            sent.append(Sent(method=request.method.upper(), where=where, status=status, failed=failed))
        return tuple(sent)


def effect_of_expected(effect: str, sights: Sequence[OutcomeCheck]) -> str:
    """What :meth:`BrowserSession._effect` found, as the report of a step that named what it expects says it (item
    1145). That the page stayed as it was for half a second is not said once what the step expected was seen: it came
    later. When it was not seen, it is said without the advice to reach the element another way, which would send the
    step a second time while its expectation says where it stands."""
    if not effect.startswith(PAGE_UNCHANGED):
        return effect
    return effect.removesuffix(_UNCHANGED_ADVICE) if holds_back(sights) else ""


def _dispatch_of(error: BrowserError) -> Dispatch:
    """Whether a step that failed with ``error`` went out: one refused before anything was sent, whose click
    something in front took, or whose press Playwright tried and never made (item 1158: its element was not shown
    and still in time, nor, for a click, enabled), did not; any other may have."""
    if isinstance(error, StepNotSent):
        return "not_sent"
    # A press that was made may have landed, though an earlier try of it was covered (item 3684).
    if error.context.get(MAY_HAVE_LANDED):
        return "unknown"
    if error.context.get("covered_by") or error.context.get(NEVER_PRESSED):
        return "not_sent"
    return "unknown"


# How :func:`describe_surprise` begins when the page went to another address.
_NAVIGATED: str = "the page navigated to"
# What :func:`_what_moved` says of a page whose documents could not be read: it counts as changed, and checks nothing.
_UNREAD: str = "the page could not be read"
# A page that changed after Dot's last look and before a step changes by itself (a clock, a feed, a carousel, a poll),
# so a change of its content or a request after the step does not tell what the step did (item 1744): such a change is
# no check. A change within this much of the look is the look's own (the page settling while it was read).
_LOOK_SLACK_S: float = 0.05
_CONTENT: str = "its content changed"
_REQUESTED: str = "it sent a request"


def changed_by_itself(quiet_ms: float | None, read_at: float, looked_at: float, asked: bool) -> bool:
    """Whether a page changed after Dot last looked at it (``looked_at``) and before the look before a step, read at
    ``read_at`` (both ``time.monotonic()``) and ``quiet_ms`` after its last change, or started a request in between
    (``asked``): what the model acts on had changed by itself (a clock, a feed, a poll). Not known for a page Dot has
    not looked at. :data:`_LOOK_SLACK_S` takes up the time a look takes."""
    if looked_at <= 0.0:
        return False
    return asked or (quiet_ms is not None and read_at - quiet_ms / 1000.0 > looked_at + _LOOK_SLACK_S)


def _looked(tab: Tab) -> None:
    """Dot has just looked at ``tab``'s page (a view, or the end of a step it ran, item 1744): what changes after this
    and before the next step changed by itself."""
    tab.looked_at = time.monotonic()
    tab.looked_requests = tab.requests


def _reaction(moved: str, busy: bool) -> OutcomeCheck:
    """The check of a step after which ``moved`` changed: verified, unless the page changes by itself and what changed
    is its content or a request, which it may have made on its own."""
    if busy and moved in (_CONTENT, _REQUESTED):
        return OutcomeCheck(
            condition=PAGE_REACTED,
            status="uncertain",
            evidence=f"{moved}, but the page was changing by itself before the step",
            reason="look at what the step was for before sending it again, so nothing is sent twice",
        )
    return page_reacted(moved)


def _what_moved_on(surprise: str) -> str:
    """What a step's :func:`describe_surprise` says changed, in the words of its check."""
    return "its address changed" if surprise.startswith(_NAVIGATED) else "a tab, a dialog or a download came or went"


def _what_moved(pulse: Pulse, after: Pulse, at_point: bool, requested: bool, surprise: str | None) -> str | None:
    """What changed on a page between two looks around a step (item 739), in the words of its check (item 1744), the
    weightiest first; ``None`` when nothing did. ``requested``: the page asked for something; ``surprise``:
    :func:`describe_surprise` of the step (a new address, a tab or a dialog)."""
    if after.changes is None or pulse.changes is None:
        return _UNREAD
    if surprise is not None:
        return _what_moved_on(surprise)
    if requested:
        return _REQUESTED
    if after.changes != pulse.changes:
        return _CONTENT
    if at_point and focus_landed(pulse.focus, after.focus):
        return "the keyboard went to a field"
    return None


@dataclass(frozen=True, slots=True)
class _Effect:
    """What a step that should change the page did: the words its line says, and its check (``None`` when the page
    could not be read)."""

    words: str
    check: OutcomeCheck | None


def _checks_of(
    own: tuple[OutcomeCheck, ...], sights: tuple[OutcomeCheck, ...], reaction: OutcomeCheck | None
) -> tuple[OutcomeCheck, ...]:
    """The checks of a step that went through: what it wrote read back and what it was expected to show, and, when
    neither was checked, whether the page reacted to it (item 1744), which says less than either."""
    checks: tuple[OutcomeCheck, ...] = (*own, *sights)
    return checks if checks or reaction is None else (reaction,)


def _moves_the_page(step: Step) -> bool:
    """Whether ``step`` is meant to change the page, so that a step that does not is told (item 739)."""
    return step.action in _MOVING_ACTIONS or (step.action == "press" and (step.key or "").lower() == "enter")


def describe_surprise(before: _Watch, after: _Watch) -> str | None:
    """Why a batch should stop after a step, or ``None`` when the page behaved as expected."""
    if after.closed:
        return closed_tab_stop(after.url)
    if after.tabs > before.tabs:
        return (
            "a new tab opened; use browser_switch_tab to work in it, or, for a site that allows one tab, close it and "
            "open its address here with browser_open"
        )
    if after.tabs < before.tabs:
        return "a tab was closed"
    if after.events != before.events:
        return "a dialog, download or file chooser appeared (see notes)"
    if urldefrag(after.url).url != urldefrag(before.url).url:
        return f"{_NAVIGATED} {short_address(after.url, _SHOWN_URL_CHARS)}"
    return None


def _error_detail(error: BrowserError) -> str:
    covered_by: object = error.context.get("covered_by")
    if isinstance(covered_by, str) and covered_by:
        return (
            f"{error.message}: something lies in front of the element and takes the click ({covered_by}). Answer or "
            "close it first (its Close, X, Accept, Reject or No thanks button, or press Escape), then try again"
        )
    raw: object = error.context.get("error")
    return f"{error.message}: {raw}" if isinstance(raw, str) and raw else error.message


@dataclass(frozen=True)
class RenderedDocument:
    """A page read in a scratch tab: the address it ended on, the status of its last main response and its HTML after
    JavaScript ran."""

    url: str
    status: int
    html: str


@dataclass(frozen=True)
class PageReady:
    """What a page read waits for after it settled: an element ``selector`` matches, for at most ``wait_ms``. A page
    whose scripts fetch what it shows after it parsed (a timeline, an activity list) shows it seconds after the DOM went
    quiet once; a page that never shows one is read as it is when the wait ends."""

    selector: str
    wait_ms: int


def _note_main_status(page: Page, response: Response, statuses: list[int], documents: list[Response]) -> None:
    """Keep the status of each main-frame document response, so a bot wall that reloads into the page is read right,
    and the response itself, which says what Chrome connected to (:meth:`BrowserSession._require_public`)."""
    if response.frame == page.main_frame and response.request.is_navigation_request():
        statuses.append(response.status)
        documents.append(response)


def _first_read_status(navigation: Navigation, url: str) -> int | None:
    """The initial response status of a scratch read's ``navigation`` to ``url``, raising :class:`BrowserError` when
    neither a status nor a redirect target was seen (the address started a download instead of a page)."""
    if navigation.status is None and navigation.redirected_to is None:
        raise BrowserError("the address started a download, not a page: browser_open saves it", {"url": url})
    return navigation.status


async def _settle_read_page(page: Page, config: BrowserConfig, first: int | None, ready: PageReady | None) -> None:
    """Wait for a bot wall on ``page`` to reload when ``first`` is a challenge status, settle its DOM, and, when
    ``ready`` names a late element, wait for that element to attach and settle the DOM again."""
    if first in _CHALLENGE_STATUS:
        with contextlib.suppress(PlaywrightError):
            await page.wait_for_event("load", timeout=_CHALLENGE_WAIT_MS)
    timeout_ms: int = _ms(config.navigation_timeout_s)
    await wait_dom_quiet(page, config.settle_quiet_ms, config.settle_max_ms, timeout_ms)
    if ready is None:
        return
    # Not there in time: the page is read as it is, and its reader tells what it lacks. There: what the page draws
    # with it (the rest of a list drawn in batches) gets the same quiet window as the page did.
    try:
        await page.wait_for_selector(ready.selector, state="attached", timeout=ready.wait_ms)
    except PlaywrightTimeoutError:
        return
    await wait_dom_quiet(page, config.settle_quiet_ms, config.settle_max_ms, timeout_ms)


def _require_read_landing(
    landed: str,
    refused: _Refusal | None,
    config: BrowserConfig,
    server: ServerConfig,
) -> None:
    """Raise :class:`ForbiddenUrlError` when a scratch read ended on Chrome's error page for a ``refused`` request or
    on an address ``landed`` that the browser URL rules forbid."""
    if refused is not None and landed.startswith(_ERROR_PAGE):
        raise ForbiddenUrlError(
            "the page was sent to a URL that may not be opened; the request was refused",
            refused.url,
            refused.reason,
            "document",
        )
    verdict: UrlVerdict = check_browser_url(landed, config.allowed_hosts, config.blocked_hosts, server)
    if not verdict.allowed:
        raise ForbiddenUrlError(
            "the page ended up on a URL that may not be opened",
            landed,
            verdict.reason,
            "document",
        )


async def _read_page_html(page: Page, url: str) -> str:
    """Read the rendered HTML of ``page`` opened for ``url``, translating a Playwright failure to
    :class:`BrowserError`."""
    try:
        return await page.content()
    except PlaywrightError as error:
        raise BrowserError(
            "reading the page failed",
            {"url": url, "error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)},
        ) from error


def _rendered_document(
    url: str,
    landed: str,
    html: str,
    first: int | None,
    statuses: Sequence[int],
) -> RenderedDocument:
    """Build the :class:`RenderedDocument` for ``url`` from ``landed``, ``html``, the initial ``first`` status and any
    main-frame ``statuses`` heard on the tab, raising :class:`BrowserError` when no response status was seen."""
    status: int | None = statuses[-1] if statuses else first
    if status is None:
        raise BrowserError(
            "the page redirected and its answer was not seen, so it is not read as a page",
            {"url": url, "landed": truncate_middle(landed, _LAUNCH_ERROR_CHARS)},
        )
    return RenderedDocument(url=landed, status=status, html=html)


async def _close_given_up(launching: asyncio.Task[BrowserContext]) -> None:
    """Close the Chrome of a launch that was given up, once the launch is over, in ``_TIDY_MOST_S`` at most; a launch
    that failed started none."""
    try:
        async with asyncio.timeout(_TIDY_MOST_S):
            context: BrowserContext = await launching
            await context.close()
    except TimeoutError:
        _log.warning("browser_launch_given_up_not_closed", waited_s=_TIDY_MOST_S)
        return
    except PlaywrightError as error:
        _log.info("browser_launch_given_up_failed", error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS))
        return
    _log.info("browser_launch_given_up_closed")


async def _to_its_end(work: Coroutine[object, object, None]) -> None:
    """Wait for ``work`` to its end though the caller is cancelled again meanwhile, so that what the caller holds for it
    (an admission of the owner's hold, a lock) is held as long as it runs."""
    task: asyncio.Task[None] = asyncio.create_task(work)
    while not task.done():
        with suppress(asyncio.CancelledError):
            await asyncio.wait({task})
    task.result()


@dataclass(frozen=True)
class _FrontBefore:
    app_pid: int
    chrome_pid: int
    permit: FocusPermit


def _tab_to_tell(thread: ThreadTabs, first: Tab | None) -> Tab | None:
    """The tab of ``thread`` a note reaches the run on (item 4017): ``first``, else its current tab, else any, as long
    as its page is open, since nothing reads a closed tab's notes again; ``None`` when the thread has none."""
    current: list[Tab] = thread.tabs[thread.active : thread.active + 1]
    return next(
        (tab for tab in (first, *current, *thread.tabs) if tab is not None and not tab.page.is_closed()),
        None,
    )


def _tell_waiting_notes(thread: ThreadTabs, tab: Tab) -> None:
    """Give ``tab``, a tab ``thread`` has now, the notes that waited for one (item 4017)."""
    while thread.waiting_notes:
        add_note(tab, thread.waiting_notes.popleft())


class BrowserSession:
    """Owns the connection to Chrome. Every public method takes the id of the thread whose tabs it works on.

    ``profile_dir`` is the user data directory that Dot's own Chrome runs on or, in attach mode, the data directory of
    the Chrome the user has open. Chrome and the Playwright driver can die at any moment. A call that meets the loss
    fails with a ``BrowserError`` and the next call starts or connects again; nothing is retried behind the model's
    back, because a click must not repeat."""

    def __init__(
        self,
        config: BrowserConfig,
        server: ServerConfig,
        profile_dir: Path,
        downloads_dir: Path,
        kept: Callable[[], frozenset[str]],
        *,
        owner_hold: RemoteHold | None = None,
    ) -> None:
        self._owner_hold = owner_hold if owner_hold is not None else RemoteHold(lambda *_: False)
        self._config: BrowserConfig = config
        # The chats whose tabs the idle reaper keeps: those of the runs at work (:func:`threads_to_release`).
        self._kept: Callable[[], frozenset[str]] = kept
        # Whose interface the browser never opens (:func:`check_browser_url`).
        self._server: ServerConfig = server
        self._profile: Path = profile_dir
        self._downloads: Path = downloads_dir
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._launch_lock: asyncio.Lock = asyncio.Lock()
        self._tab_lock: asyncio.Lock = asyncio.Lock()
        self._threads: dict[str, ThreadTabs] = {}
        # What a chat is still to be told once its tabs are released, by chat (item 4024): a note that waited for
        # its next tab (item 4017) is not dropped with the tabs, and its next tab carries it.
        self._kept_waiting_notes: dict[str, deque[str]] = {}
        # The values filled into each thread's pages from the password manager (item 493), which no result of the
        # browser tools of the thread shows, each with the monotonic time it is let go at (:func:`values_to_keep`): kept
        # apart from its tabs, which an idle thread lets go of while its chat goes on.
        self._vault_values: dict[str, dict[str, float]] = {}
        # The cookie values of the sites a thread's scripts ran in (item 533), which no result of the browser tools
        # shows either, kept as long as the daemon runs.
        self._cookie_values: dict[str, set[str]] = {}
        # The passwords and one-time codes among them, with the moment each stops being named in a refusal or a log line
        # (a password's comes when no chat holds it any more): the words Dot writes of an address are made without them
        # (:meth:`_shown`), whatever tab they went into. Nothing is decided by this list.
        self._vault_secrets: dict[str, float] = {}
        # The same values by the tab each was typed into, with the moment each stops being kept out of addresses: no
        # request of a document of that tab's page, of the origin the value was typed into, carries one in its address
        # (:meth:`_judge`). Only these tabs are held to a value, and until Dot opens an address there (item 4459): no
        # script of a run runs in one meanwhile, so no run can try addresses there and read which were refused. A tab
        # that was never filled, in any chat and of any origin, is judged by the rules on addresses alone (item 621,
        # F3).
        self._kept_out: dict[Page, dict[HeldValue, float]] = {}
        # The profiles of Dot's own Chrome that a login was filled into since their session files were last deleted
        # (item 621): a form it sent by POST has its body in them, until Chrome has exited and they are deleted. By
        # profile, not a flag of the session: a switch to another profile, made while the Chrome of the one that was
        # filled had not yet exited, leaves that one to be cleaned when Chrome next starts on it, and the profile it
        # went to is not cleaned for it.
        self._filled_profiles: set[Path] = set()
        self._initial_pages: list[Page] = []
        self._adopting: set[asyncio.Task[None]] = set()
        # The answers under way to requests Chrome holds (:meth:`_guard_hops`), and by page the navigation of its main
        # frame that the rules refused last, which the error page the page then shows is about.
        self._answering: set[asyncio.Task[None]] = set()
        self._refusals: dict[Page, _Refusal] = {}
        # The pages of Dot's own Chrome whose requests a Fetch session of their own judges (:meth:`_guard_hops`), each
        # with the setting up of its session, which a navigation of the page waits for.
        self._guarded: dict[Page, asyncio.Task[None]] = {}
        # The navigations of each page, and of its frames, to what they showed before, until their request is answered
        # (item 4111): going back to a page brings its frames back too.
        self._asked_again: dict[Page, set[str]] = {}
        self._form_frames: FormFrames = FormFrames(self._listen_to_frame)
        # The pages whose requests the web tools hold to the public internet, each before it is sent (item 1319): the
        # scratch tab of a read for them, and the run's tab while a crawl renders a page in it. Only in Dot's own
        # Chrome, whose requests Dot answers; no other tab is in it, so the browser tools reach what they did.
        self._public_only_pages: set[Page] = set()
        # What the last look at a host's addresses found, for _PUBLIC_HOST_TTL_S: the host's refusal, or None.
        self._public_hosts: dict[str, tuple[float, str | None]] = {}
        self._reaper: asyncio.Task[None] | None = None
        # The watch for another Dot process that asks for the profile of Dot's own Chrome (item 1198).
        self._handing: asyncio.Task[None] | None = None
        # The uses of Chrome under way that no chat's tabs hold (a page read for the web tools, a count of the cookies),
        # and when Chrome was last started or such a use ended: the idle close counts both as uses (item 454).
        self._uses: int = 0
        self._used_at: float = time.monotonic()
        self._closed: bool = False
        # Tabs of Dot's that could not be closed (items 1297 and 4460): the reaper's round tries them again.
        self._strays: set[Page] = set()
        # Pages of Dot's own Chrome that no thread holds and Chrome names no opener of ours for (item 3971), by page:
        # registered as a tab is, so their downloads and dialogs are held as a tab's are, and forgotten as they close.
        # They are not closed: the owner may have opened one there, or had it handed to that Chrome.
        self._orphans: dict[Page, Tab] = {}
        # The tab the owner last pressed something in with a modifier held, by whose it is, and when.
        self._owner_pressed: tuple[Lineage | None, float] = (None, float("-inf"))
        # Orphans whose landing is being checked now, so one landing is not reset twice at once.
        self._orphan_checking: set[Page] = set()
        # What each new page raised before Dot knew whose it is, and the thread of every tab of Dot's by Chrome's id
        # of it, also once the tab is closed (item 3993).
        self._early: dict[Page, EarlyEvents] = {}
        self._lineages: Lineages = Lineages()
        # The front of the Mac around Dot's own Chrome (item 118): Chrome's process, the application that had the front
        # when a thread last began to act, and the checks under way that give the front back after a page's own tab.
        self._chrome_pid: int | None = None
        self._front_before: _FrontBefore | None = None
        self._front_returns: set[asyncio.Task[None]] = set()
        # The Chrome of the user went away (quit, restarted, the connection broke) since Dot was last connected to it,
        # and Dot waits now for its Allow (item 341): what the browser card and a call that meets the loss say.
        self._lost: bool = False
        self._waiting_allow: bool = False
        # The address Dot's Chrome was closed for, to be opened in a plain window the owner passes its check in
        # (:meth:`hand_off`, item 4071), and the ``browser_captcha`` calls in a row that left a check of a chat and a
        # host standing.
        self._handed_over: str | None = None
        self._check_tries: dict[tuple[str, str], _CheckTries] = {}
        # When a wait for that Allow last ran out (item 699): for ``UNANSWERED_HOLD_S`` from then a connection for a
        # chat whose run nobody watches (``_unattended``, a schedule's or a watcher's) fails at once instead of waiting
        # ``attach_timeout_s`` again.
        self._unanswered_at: float | None = None
        self._unattended: Callable[[str], bool] = _none_unattended
        # Told when Dot connects again to a Chrome of the user that went away, before Chrome asks for its Allow, and the
        # tellings under way: the connection does not wait for them.
        self._on_reconnect: Callable[[], Awaitable[None]] | None = None
        self._telling: set[asyncio.Task[None]] = set()
        # The browser contexts the payment guard of page scripts reports through and is an init script of (item
        # 2976), each marked once done, and how many presses on a control that pays it stopped in each page: a
        # script's call fails when its pages stopped one while it ran.
        # One chat's first script binds and adds the guard at a time: two chats' first scripts would both find the
        # context unbound across the awaits, and the second binding is refused.
        self._guard_lock: asyncio.Lock = asyncio.Lock()
        self._guard_bound: BrowserContext | None = None
        self._guarded_context: BrowserContext | None = None
        # In the Chrome of the user the guard is each tab of Dot's own (item 4050): the pages given it, so no
        # tab of the owner's has it. A tab is given it as it is taken in once a script has run in this
        # connection (:meth:`_guard_payments` sets ``_script_ran``); before any script no tab of Dot's has it,
        # as none had before the first script when the guard was the context's, and a page's own late submit
        # after a press the owner approved is not stopped in silence. Putting it into a page is that page's
        # lock alone, never the session's: a page whose renderer is busy never answers, and one such popup
        # stopped every chat while the session's lock was held across it. The pages whose stopped presses are
        # already heard on their console, so the listener is bound once, before the wait that may not answer.
        self._payment_guarded_pages: set[Page] = set()
        self._page_guard_locks: dict[Page, asyncio.Lock] = {}
        self._guard_listening_pages: set[Page] = set()
        self._script_ran: bool = False
        self._stopped_presses: dict[Page, int] = {}
        # Chrome's ids of the tabs this session has open in the Chrome of the user, kept in the ledger (item 703) so
        # that a Dot that did not end cleanly has them closed by the next; the writes go one at a time.
        self._dot_targets: set[str] = set()
        self._ledger_lock: asyncio.Lock = asyncio.Lock()
        self._ledger_writes: set[asyncio.Task[None]] = set()

    # ------------------------------------------------------------------ lifecycle

    def tell_reconnects(self, notice: Callable[[], Awaitable[None]]) -> None:
        """Have ``notice`` told each time Dot connects again to a Chrome of the user that went away (item 341): Chrome
        asks for Allow again then, maybe behind another window, while the step that needs it waits."""
        self._on_reconnect = notice

    @property
    def lost(self) -> bool:
        """Whether the Chrome of the user went away since Dot was last connected to it."""
        return self._lost

    @property
    def waiting_allow(self) -> bool:
        """Whether Dot waits now for the Chrome of the user to let it connect (its Allow)."""
        return self._waiting_allow

    async def _driver(self) -> Playwright:
        if self._playwright is None:
            ignore_repeated_frame_detach()
            self._playwright = await async_playwright().start()
        return self._playwright

    async def _ensure_context(self, unattended: bool = False) -> BrowserContext:
        """The browser context, connected or started first; ``unattended`` says the call is of a run nobody watches."""
        async with self._launch_lock:
            if self._closed:
                raise BrowserError("the browser session was closed", {})
            if self._context is not None:
                return self._context
            try:
                opened: _Opened = await self._open(unattended)
            except Exception as error:
                lost: Playwright | None = self._playwright
                if lost is None or not driver_lost(error):
                    raise
                await self._discard_driver(lost)
                raise connection_broke(error) from error
            return self._arm(opened)

    async def _open(self, unattended: bool) -> _Opened:
        match self._config.mode:
            case "own":
                return await self._launch_own()
            case "attach":
                return await self._attach(unattended)

    async def _ask_for_profile(self) -> int | None:
        """Ask the Dot process whose own Chrome holds the profile (a ``dotx run`` beside the daemon, or the
        daemon beside it) to let go of it (item 1198, :meth:`_hand_over_when_asked`), and wait up to
        ``_HANDOVER_WAIT_S`` for it to: the pid of the Chrome that still holds the profile then, ``None`` once it is
        free."""
        request: Path = await asyncio.to_thread(ask_handover, self._profile, os.getpid())
        try:
            for _ in range(int(_HANDOVER_WAIT_S / _CHROME_EXIT_POLL_S)):
                holder: int | None = await asyncio.to_thread(profile_holder_pid, self._profile)
                if holder is None:
                    _log.info("browser_profile_handed_over", profile=str(self._profile))
                    return None
                await asyncio.sleep(_CHROME_EXIT_POLL_S)
            return await asyncio.to_thread(profile_holder_pid, self._profile)
        finally:
            await asyncio.to_thread(withdraw_handover, request)

    async def _launch_own(self) -> _Opened:
        """Start Dot's own Chrome (:meth:`_start_own`) with the profile held for the start (item 554): an import of
        sign-ins (``dotx browser import-chrome``) swaps files into a profile that no Chrome has open, and runs not at
        all while a Chrome is starting on it; a start is refused while an import is under way. So is one while the owner
        holds the Mac from the phone (item 3773), for a read either: its window would open under their hand. A hold
        asked for meanwhile waits for the start. The Chrome of the user is only connected to, which may wait for the
        owner's Allow: no hold waits for that."""
        with self._owner_hold.admit(self._owner_hold.ticket()), held_for_start(self._profile):
            return await self._start_own()

    async def _observe_startup_front(self) -> tuple[AppInfo, FocusPermit] | None:
        if self._config.headless or self._config.raise_window or (permit := focus_permit(self._owner_hold)) is None:
            return None
        app = await asyncio.to_thread(focused_app)
        return None if app is None else (app, permit)

    async def _restore_startup_front(self, before: tuple[AppInfo, FocusPermit] | None) -> None:
        chrome = self._chrome_pid
        if before is not None and chrome is not None:
            app, permit = before
            await run_focus(lambda stop: give_focus_back(app, chrome, permit, stop))

    def _incognito(self) -> bool:
        """Whether Dot's own Chrome is on Incognito, by the folder it opens: a check of the sign-ins of a profile opens
        that profile whatever ``[browser] profile`` names (:func:`~dotagent.browser.readable.readable_cookies`)."""
        return self._profile == browser_incognito_dir()

    async def _own_program(self, keychain: KeychainMode) -> Path | None:
        """The program of Dot's copy of the Chrome ``[browser] channel`` names (item 4091), once the profile is one it
        can start on with every sign-in in it (:func:`~dotagent.browser.carry.fit_profile`); ``None`` for a channel
        that names no Chrome app, whose program Playwright finds: the cookies a carry was cut off with are put back for
        it too."""
        config: BrowserConfig = self._config
        if not is_real_chrome(config.channel):
            await undo_cut_off(self._profile)
            return None
        app: Path = await asyncio.to_thread(own_app, config.channel)
        if not self._incognito():
            await fit_profile(self._profile, app, keychain)
        return app_program(app)

    async def _until_it_draws(self, context: BrowserContext) -> None:
        """Wait until the Chrome that was just started draws its first page (:func:`draws_within`): 0.1 s, or up to 12 s
        the first time a new copy of Chrome runs."""
        if context.pages and not await draws_within(context.pages[0], _FIRST_FRAME_S):
            _log.warning("browser_draws_nothing", profile=str(self._profile), waited_s=_FIRST_FRAME_S)

    async def _start_own(self) -> _Opened:
        """Start Dot's own Chrome on its own profile, taking DevTools connections on ``[browser] debug_port`` when
        one is set (item 265): a port another program holds stops the start, so that a script told the address does not
        reach that program instead."""
        config: BrowserConfig = self._config
        self._require_not_handed_over()
        holder: int | None = await asyncio.to_thread(profile_holder_pid, self._profile)
        if holder is not None and await asyncio.to_thread(started_by_dot, holder):
            holder = await self._ask_for_profile()
            if holder is not None:
                raise BrowserError(
                    "Dot's browser is in use by a run of another Dot process (the daemon or a dotx command); it is "
                    "let go once that run no longer uses it: wait and try again, and do not quit Chrome",
                    {"profile": str(self._profile), "pid": holder},
                )
        if holder is not None:
            raise BrowserError(
                "the Dot browser profile is open in another process; close that Chrome window and try again",
                {"profile": str(self._profile), "pid": holder},
            )
        if config.debug_port and await asyncio.to_thread(port_is_taken, config.debug_port):
            raise port_taken(config.debug_port)
        # No Chrome holds the profile: what a Chrome that ended on its own left of a form it sent goes (item 621).
        if self._profile in self._filled_profiles:
            await asyncio.to_thread(clear_session_files, self._profile)
            self._filled_profiles.discard(self._profile)
        # Incognito starts with nothing, however its last Chrome ended (item 355).
        if self._incognito():
            await asyncio.to_thread(empty_incognito)
        # Chrome reads the zoom it draws pages at from the profile when it starts (item 358), and whether it gives the
        # cookies of its last run without an expiry back (item 453).
        await asyncio.to_thread(write_default_zoom, self._profile, config.zoom)
        await asyncio.to_thread(keep_session_cookies, self._profile)
        await asyncio.to_thread(save_opened_pdfs, self._profile)
        keychain: KeychainMode = await asyncio.to_thread(read_keychain_mode, self._profile)
        program: Path | None = await self._own_program(keychain)
        playwright: Playwright = await self._driver()
        # With the window kept in the background (item 97), whoever has the focus now gets it back after the launch.
        earlier = await self._observe_startup_front()
        launching: asyncio.Task[BrowserContext] = asyncio.create_task(
            playwright.chromium.launch_persistent_context(
                user_data_dir=str(self._profile),
                channel=config.channel if program is None else None,
                executable_path=program,
                headless=config.headless,
                # A page fills the window, or has the size Settings › Access › Browser gave it (item 354).
                viewport=None
                if config.fit_window
                else {"width": config.viewport_width, "height": config.viewport_height},
                no_viewport=config.fit_window,
                color_scheme=color_scheme(config.appearance),
                accept_downloads=True,
                # A service worker of a page would fetch on the page's behalf from outside the route that reads the
                # URL rules (``_EVERY_URL``); none is registered (``_NO_SERVICE_WORKER``).
                service_workers="block",
                # Playwright adds --no-sandbox unless asked not to; Chrome then shows its "unsupported flag" banner.
                chromium_sandbox=True,
                # The cookies of the profile must be read with the key they were written with (see keychain.py).
                ignore_default_args=[*SWITCHES_LEFT_OUT, *playwright_defaults_to_drop(keychain)],
                args=[*LAUNCH_ARGS, *keychain_switches(keychain), *devtools_switches(config.debug_port)],
            )
        )
        try:
            context: BrowserContext = await asyncio.shield(launching)
        except asyncio.CancelledError:
            # Given up while Chrome starts (its run stopped): the launch goes on in the driver, and the Chrome it starts
            # would keep the profile locked with nothing to close it. A second cancellation (Dot stops) waits for that
            # too: a hold given before it is closed would have a window of Dot's open under the owner's hand.
            await _to_its_end(_close_given_up(launching))
            raise
        except PlaywrightError as error:
            raise BrowserError(
                "Chrome could not be started; install Google Chrome or change browser.channel",
                {
                    "channel": config.channel,
                    "headless": config.headless,
                    "profile": str(self._profile),
                    "error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
                },
            ) from error
        _log.info(
            "browser_started",
            mode=config.mode,
            channel=config.channel,
            program=None if program is None else str(program),
            headless=config.headless,
            raise_window=config.raise_window,
            debug_port=config.debug_port,
            profile=str(self._profile),
            keychain=keychain,
        )
        # Until the session holds the context, nothing else would close this Chrome: one that is left running keeps
        # the profile locked, and every later launch is refused.
        try:
            # Before any page of it is used: the rules read every request of this Chrome (``_EVERY_URL``).
            await context.route(_EVERY_URL, self._on_request)
            await context.add_init_script(_NO_SERVICE_WORKER)
            self._chrome_pid = None if config.headless else await asyncio.to_thread(chrome_to_watch, self._profile)
            await self._restore_startup_front(earlier)
            await self._until_it_draws(context)
        except BaseException:
            self._chrome_pid = None
            await context.close()
            raise
        return _Opened(context=context, spare_pages=tuple(context.pages))

    async def _attach(self, unattended: bool) -> _Opened:
        """Connect to the Chrome the user has open and work in the browser context it already has. Chrome asks the
        user to click Allow; the connection waits for the answer for ``attach_timeout_s``. A call of a run nobody
        watches (``unattended``) fails at once instead while an Allow nobody clicked is recent (item 699)."""
        config: BrowserConfig = self._config
        unanswered: float | None = self._unanswered_at
        if unattended and unanswered is not None and time.monotonic() - unanswered < UNANSWERED_HOLD_S:
            # Nobody clicked Allow a moment ago: a run of a schedule or a watcher does not wait for it again at every
            # call. A run the owner started still waits, as they may be there to click; after the hold, so does this.
            raise BrowserError(
                f"a connection to Chrome went unanswered {time.monotonic() - unanswered:.0f} s ago (Allow not "
                "clicked, or a question open in a tab), and Dot asks again only "
                f"after {UNANSWERED_HOLD_S:g} s: nobody may be at the Mac. Go on without the browser where you can "
                "(the web tools read pages), or try the browser again later",
                {"data_dir": str(self._profile), "hold_s": UNANSWERED_HOLD_S},
            )
        endpoint: DebugEndpoint = await asyncio.to_thread(read_debug_endpoint, self._profile)
        playwright: Playwright = await self._driver()
        again: bool = self._lost
        if again and self._on_reconnect is not None:
            self._tell(self._on_reconnect)
        self._waiting_allow = True
        try:
            browser: Browser = await playwright.chromium.connect_over_cdp(
                endpoint_url(endpoint),
                timeout=_ms(config.attach_timeout_s),
                # Chrome runs on this Mac, and Playwright must not put its own emulation or download handling on it.
                is_local=True,
                no_defaults=True,
            )
        except PlaywrightError as error:
            # A wait that ran out says so: Chrome's Allow was not clicked in time, or Chrome did not answer. A tab
            # of the user's with a question up does not answer a new connection either, and the connection waits
            # the whole limit on it (measured, item 4050), so the error names that too, and Dot does not answer
            # the question for the user.
            timed_out: bool = isinstance(error, PlaywrightTimeoutError)
            if timed_out:
                self._unanswered_at = time.monotonic()
            waited: str = f" (no answer within {config.attach_timeout_s:g} s)" if timed_out else ""
            question: str = (
                f"; keep a Chrome window open, click Allow when Chrome asks, and check that remote debugging "
                f"is on ({INSPECT_PAGE})"
                + (
                    ". If you already clicked Allow, a question may be open in one of your own tabs in Chrome (or a "
                    "tab is not responding); answer it there and try again: a tab with a question up does not answer "
                    "a new connection, and Dot does not answer it for you"
                    if timed_out
                    else ""
                )
            )
            raise BrowserError(
                (CHROME_RESTARTED if again else "Chrome did not accept the connection") + waited + question,
                {
                    "data_dir": str(self._profile),
                    "port": endpoint.port,
                    "waited_s": config.attach_timeout_s,
                    "error": truncate_middle(redact_endpoint(str(error)), _LAUNCH_ERROR_CHARS),
                },
            ) from error
        finally:
            self._waiting_allow = False
        self._lost = False
        self._unanswered_at = None
        if not browser.contexts:
            await browser.close()
            raise BrowserError(
                "Chrome has no browser context to open tabs in", {"data_dir": str(self._profile), "port": endpoint.port}
            )
        context: BrowserContext = browser.contexts[0]
        browser.on("disconnected", self._on_browser_disconnected)
        self._browser = browser
        await self._close_left(browser)
        _log.info("browser_attached", port=endpoint.port, version=browser.version, tabs=len(context.pages))
        return _Opened(context=context, spare_pages=())

    def _tell(self, notice: Callable[[], Awaitable[None]]) -> None:
        """Have ``notice`` told beside the connection, which does not wait for it (item 341): Chrome asks for its Allow
        meanwhile, and a notice that fails (a notification macOS did not show) is logged, never in the connection's
        way."""

        async def telling() -> None:
            await notice()

        task: asyncio.Task[None] = asyncio.create_task(telling())
        self._telling.add(task)
        task.add_done_callback(self._told)

    def _told(self, task: asyncio.Task[None]) -> None:
        self._telling.discard(task)
        if task.cancelled():
            return
        error: BaseException | None = task.exception()
        if error is not None:
            _log.warning("browser_reconnect_notice_failed", error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS))

    def _arm(self, opened: _Opened) -> BrowserContext:
        config: BrowserConfig = self._config
        context: BrowserContext = opened.context
        context.set_default_timeout(_ms(config.action_timeout_s))
        context.set_default_navigation_timeout(_ms(config.navigation_timeout_s))
        for page in context.pages:
            # Open before the connection: no tab of a chat unless one is made of it (:meth:`_register`). In the
            # Chrome of the user it is their tab, and its questions wait for them (item 4050).
            early: EarlyEvents = self._listen_early(page)
            if config.mode == "attach":
                early.leave()
            else:
                early.no_tab()
        context.on("page", self._on_page)
        context.on("dialog", self._on_context_dialog)
        context.on("close", self._on_context_closed)
        self._initial_pages = list(opened.spare_pages)
        self._context = context
        self._used_at = time.monotonic()
        if self._reaper is None:
            self._reaper = asyncio.create_task(self._reap_idle())
        if self._handing is None and self._config.mode == "own":
            self._handing = asyncio.create_task(self._hand_over_when_asked())
        return context

    def _on_context_closed(self, context: BrowserContext) -> None:
        if self._closed or context is not self._context:
            return
        _log.warning("browser_context_closed", threads=len(self._threads))
        self._forget_tabs()
        self._context = None

    def _on_browser_disconnected(self, browser: Browser) -> None:
        """Chrome quit, or the connection to it broke. A later connection must not be mistaken for this one, and the
        next call connects again, which Chrome asks the user to allow again (item 341)."""
        if self._closed or browser is not self._browser:
            return
        _log.warning("browser_disconnected", threads=len(self._threads))
        self._forget_tabs()
        self._context = None
        self._browser = None
        self._lost = True

    def _forget_tabs(self) -> None:
        # The Chrome they were in is gone, and its ids with it.
        self._dot_targets.clear()
        self._initial_pages = []
        self._chrome_pid = None
        self._refusals.clear()
        self._guarded.clear()
        self._asked_again.clear()
        self._form_frames.clear()
        self._payment_guarded_pages.clear()
        self._page_guard_locks.clear()
        self._guard_listening_pages.clear()
        self._script_ran = False
        self._kept_out.clear()
        self._orphans.clear()
        self._orphan_checking.clear()
        self._early.clear()
        self._lineages.clear()
        now: float = time.monotonic()
        for thread in self._threads.values():
            # Its tabs are still listed, or the pages of the last of them closed a moment ago: Chrome's crash closes the
            # pages one by one before it tells that the context is gone.
            if thread.tabs or (thread.emptied_at and now - thread.emptied_at < _LOSS_WINDOW_S):
                thread.tabs_lost = True
            thread.emptied_at = 0.0
            thread.tabs.clear()
            thread.active = 0

    async def _discard_driver(self, lost: Playwright) -> None:
        """Forget the dead driver ``lost`` and, for Dot's own Chrome, wait for that Chrome to exit. The caller holds the
        launch lock, so no browser starts on the profile meanwhile. Of several calls that meet the same loss only the
        first has work to do: the others find the driver already forgotten. A Chrome that outlives the wait is reported
        by the next ``_ensure_context`` as the holder of the profile. The Chrome of the user does not exit with the
        driver, so there is nothing to wait for."""
        if self._playwright is not lost:
            return
        _log.warning("browser_driver_lost", threads=len(self._threads))
        self._playwright = None
        self._context = None
        self._browser = None
        self._forget_tabs()
        await lost.stop()
        if self._config.mode == "attach":
            return
        for _ in range(int(_CHROME_EXIT_WAIT_S / _CHROME_EXIT_POLL_S)):
            if await asyncio.to_thread(profile_holder_pid, self._profile) is None:
                return
            await asyncio.sleep(_CHROME_EXIT_POLL_S)

    @property
    def mode(self) -> BrowserMode:
        """Which Chrome this session works in now: Dot's own or the one the user has open."""
        return self._config.mode

    @property
    def config(self) -> BrowserConfig:
        return self._config

    @property
    def profile_dir(self) -> Path:
        return self._profile

    def chrome_pid(self) -> int | None:
        """The pid of the Chrome that holds this session's profile now (blocking: it reads the profile's lock), or
        ``None`` when none does: Dot's own Chrome while it runs (or a window opened on its profile to sign in), the
        Chrome of the user while it is open."""
        return profile_holder_pid(self._profile)

    @property
    def connected(self) -> bool:
        """Whether a Chrome is started or connected at the moment (one starts on the first call that needs it)."""
        return self._context is not None

    def set_enabled(self, enabled: bool) -> None:
        """Whether runs are offered the browser tools, for the runs that start from now on (item 354): a run at work
        keeps the tools it started with, and Chrome is not let go of."""
        self._config = self._config.model_copy(update={"enabled": enabled})
        _log.info("browser_enabled", mode=self._config.mode, enabled=enabled)

    async def set_look(self, look: PageLook) -> None:
        """How pages look from the next call on (items 354 and 358). Dot's own Chrome is let go of first, as for a
        switch, so that it starts again with the size, the colour scheme and the zoom, which is refused while a chat's
        run is at work in it; in the Chrome of the user the connection stays, and the tabs Dot opens from now on are
        told the colour scheme."""
        if self._config.mode == "own":
            await self.switch(self._config.model_copy(update=look.model_dump()), self._profile)
            return
        self._config = self._config.model_copy(update=look.model_dump())
        _log.info("browser_look", mode=self._config.mode, appearance=look.appearance)

    async def use_profile(self, profile: str) -> None:
        """Work on the profile ``profile`` of Dot's own Chrome from the next call on (item 355), as a switch does: Dot's
        own Chrome is let go of first, and the change is refused while a chat's run is at work in it. A session in the
        Chrome of the user goes on there, and takes the profile up when it is moved to Dot's own Chrome."""
        if self._config.mode == "own":
            await self.switch(self._config.model_copy(update={"profile": profile}), profile_dir(profile))
            return
        self._config = self._config.model_copy(update={"profile": profile})
        _log.info("browser_profile", mode=self._config.mode, profile=profile)

    def set_raise_window(self, raise_window: bool) -> None:
        """Whether the window is raised while a run works, from the next call on; Chrome is not restarted."""
        self._config = self._config.model_copy(update={"raise_window": raise_window})
        _log.info("browser_raise_window", raise_window=raise_window)

    def watch_for(self, unattended: Callable[[str], bool]) -> None:
        """Tell the session which chats have a run nobody watches (item 699): a schedule's, a watcher's and their
        helpers'."""
        self._unattended = unattended

    def set_remote_input(self, remote_input: bool) -> None:
        """Whether the owner may use a held run's page from the screen (item 470), from the next input on."""
        self._config = self._config.model_copy(update={"remote_input": remote_input})
        _log.info("browser_remote_input", remote_input=remote_input)

    async def set_debug_port(self, port: int) -> None:
        """The port Dot's own Chrome takes DevTools connections on (item 265; 0 for none), from its next start: Dot's
        own Chrome, when it runs on another port, is closed, so that the next call starts it on this one. Refused as
        :meth:`check_debug_port` refuses; nothing changes then."""
        async with self._launch_lock:
            await self._refuse_debug_port(port)
            if port == self._config.debug_port:
                return
            if self._config.mode == "own":
                await self._let_go()
            self._config = self._config.model_copy(update={"debug_port": port})
            _log.info("browser_debug_port", mode=self._config.mode, debug_port=port)

    async def check_debug_port(self, port: int) -> None:
        """Raise the error :meth:`set_debug_port` would refuse ``port`` with, changing nothing: the session was closed,
        a chat's run is at work in the browser (as for a switch), or another program holds the port."""
        async with self._launch_lock:
            await self._refuse_debug_port(port)

    async def _refuse_debug_port(self, port: int) -> None:
        if self._closed:
            raise BrowserError("the browser session was closed", {})
        if port == self._config.debug_port:
            return
        if port and await asyncio.to_thread(port_is_taken, port):
            raise port_taken(port)
        busy: list[JsonValue] = [*threads_in_use(self._threads, self._kept())]
        if busy:
            raise BrowserError("the browser is in use; wait for the running work to finish", {"threads": busy})

    async def switch(self, config: BrowserConfig, profile_dir: Path) -> None:
        """Work in the Chrome that ``config`` and ``profile_dir`` name from the next call on: the current one is let go
        of first (Dot's own Chrome is closed; in the Chrome of the user the tabs Dot opened are closed and the
        connection is dropped). Refused while a chat's run is at work in it (:func:`threads_in_use`), so no run loses
        the page it works on."""
        async with self._launch_lock:
            if self._closed:
                raise BrowserError("the browser session was closed", {})
            self._require_not_handed_over()
            busy: list[JsonValue] = [*threads_in_use(self._threads, self._kept())]
            if busy:
                raise BrowserError("the browser is in use; wait for the running work to finish", {"threads": busy})
            await self._let_go()
            self._config = config
            self._profile = profile_dir
            # The owner switched, so the owner is there to click Allow (item 699).
            self._unanswered_at = None
            _log.info("browser_switched", mode=config.mode, profile=str(profile_dir))

    async def let_go_of_chrome(self) -> None:
        """Close Dot's own Chrome now, so that its profile can open in a plain window where the owner signs in to sites
        (item 344); the next call that needs it starts it again. Refused while a chat's run works in it, as a switch is,
        and for the Chrome of the user, which is the owner's to close."""
        async with self._launch_lock:
            if self._closed:
                raise BrowserError("the browser session was closed", {})
            if self._config.mode != "own":
                raise BrowserError("only Dot's own Chrome is closed for signing in", {"mode": self._config.mode})
            self._require_not_handed_over()
            busy: list[JsonValue] = [*threads_in_use(self._threads, self._kept())]
            if busy:
                raise BrowserError("the browser is in use; wait for the running work to finish", {"threads": busy})
            await self._let_go()
            _log.info("browser_let_go_for_sign_in", profile=str(self._profile))

    async def aclose(self) -> None:
        """Let go of Chrome and stop the Playwright driver. Dot's own Chrome is closed; the Chrome of the user stays
        open and only the tabs Dot opened in it are closed. Safe to call more than once."""
        self._closed = True
        if self._reaper is not None:
            self._reaper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reaper
            self._reaper = None
        if self._handing is not None:
            self._handing.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._handing
            self._handing = None
        await self._let_go()
        # The ledger says, once its writes have landed, that this process has no tab left open (item 703).
        await asyncio.gather(*self._ledger_writes, return_exceptions=True)

    async def _let_go(self) -> None:
        """Close Dot's own Chrome, or close the tabs Dot opened in the Chrome of the user and drop the connection; then
        stop the Playwright driver, also when the close failed, so no driver (and no Chrome it started) is left running.
        The tabs of every thread are gone with it."""
        for task in [*self._adopting, *self._front_returns, *self._answering, *self._telling]:
            task.cancel()
        context: BrowserContext | None = self._context
        browser: Browser | None = self._browser
        self._context = None
        self._browser = None
        self._chrome_pid = None
        # Let go of on purpose: nothing went away behind Dot's back.
        self._lost = False
        try:
            if browser is not None:
                await self._detach(browser)
            elif context is not None:
                try:
                    await context.close()
                except Exception as error:
                    if not browser_gone(error):
                        raise
                    _log.warning("browser_close_failed", error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS))
        finally:
            if self._playwright is not None:
                await self._playwright.stop()
                self._playwright = None
            # What Incognito kept goes with its Chrome (item 355), also when that Chrome ended before Dot let go of it:
            # the owner quit it, or it crashed (item 554).
            if self._incognito():
                await self._empty_incognito()
            await self._clear_session_files()
            self._threads.clear()
            self._payment_guarded_pages.clear()
            self._page_guard_locks.clear()
            self._guard_listening_pages.clear()
            self._script_ran = False
            self._kept_out.clear()
            self._orphans.clear()
            self._orphan_checking.clear()
            self._early.clear()
            self._lineages.clear()
            self._initial_pages = []

    async def _clear_session_files(self) -> None:
        """Once Dot's own Chrome has exited, delete the session files it left in the profile, if a login was filled
        into one of its pages (item 621): Chrome keeps the body of a form it sent by POST in them, which can be a
        password. A Chrome that has not exited by then leaves them for the next start."""
        if self._profile not in self._filled_profiles or self._config.mode != "own":
            return
        for _ in range(int(_CHROME_EXIT_WAIT_S / _CHROME_EXIT_POLL_S)):
            try:
                holder: int | None = await asyncio.to_thread(profile_holder_pid, self._profile)
            except BrowserError as error:
                _log.warning("browser_sessions_not_cleared", error=error.message)
                return
            if holder is None:
                await asyncio.to_thread(clear_session_files, self._profile)
                self._filled_profiles.discard(self._profile)
                return
            await asyncio.sleep(_CHROME_EXIT_POLL_S)
        _log.warning("browser_sessions_not_cleared", error="a Chrome still holds the profile")

    async def _empty_incognito(self) -> None:
        """Empty Incognito's folder, unless a Chrome holds it now: a window that Sign in… opened is not Dot's to take
        the folder from, and the next start of Dot's own Chrome on Incognito empties it (item 355)."""
        try:
            holder: int | None = await asyncio.to_thread(profile_holder_pid, self._profile)
        except BrowserError as error:
            _log.warning("browser_incognito_not_emptied", error=error.message)
            return
        if holder is not None:
            _log.info("browser_incognito_held", pid=holder)
            return
        await asyncio.to_thread(empty_incognito)

    async def _write_ledger(self) -> None:
        """Write the tabs this session has open in the Chrome of the user to the ledger (item 703); a ledger that
        cannot be written is logged, and only a crash would leave its tabs behind."""
        async with self._ledger_lock:
            targets: frozenset[str] = frozenset(self._dot_targets)
            try:
                await asyncio.to_thread(ledger.record, ledger.ledger_path(), targets)
            except OSError as error:
                _log.warning("browser_ledger_not_written", error=str(error))

    async def _close_left(self, browser: Browser) -> None:
        """Close the tabs a Dot that no longer runs left in the Chrome of the user (item 703): those the ledger names,
        and that this Chrome still has under the same id. A tab of the user's, and a tab of a Dot that still runs, is
        not touched. A close that fails is logged and the connection goes on."""
        try:
            left: frozenset[str] = await asyncio.to_thread(ledger.take_left, ledger.ledger_path())
        except OSError as error:
            _log.warning("browser_ledger_unreadable", error=str(error))
            return
        if not left:
            return
        closed: int = 0
        try:
            cdp: CDPSession = await browser.new_browser_cdp_session()
            try:
                answer: dict[str, object] = await cdp.send("Target.getTargets")
                infos: object = answer.get("targetInfos")
                for info in infos if isinstance(infos, list) else []:
                    target: object = info.get("targetId") if isinstance(info, Mapping) else None
                    if isinstance(target, str) and target in left and info.get("type") == "page":
                        await cdp.send("Target.closeTarget", {"targetId": target})
                        closed += 1
            finally:
                with contextlib.suppress(PlaywrightError):
                    await cdp.detach()
        except PlaywrightError as error:
            _log.warning("browser_left_tabs_not_closed", error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS))
            return
        _log.info("browser_left_tabs_closed", named=len(left), closed=closed)

    async def _detach(self, browser: Browser) -> None:
        """Close the tabs Dot opened in the Chrome of the user, then drop the connection (Chrome keeps running)."""
        for thread_id in list(self._threads):
            await self.release_thread(thread_id)
        try:
            await browser.close()
        except Exception as error:
            if not browser_gone(error):
                raise
            _log.warning("browser_detach_failed", error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS))

    async def _reap_idle(self) -> None:
        """Release the tabs of the threads not used for ``tab_idle_s``, and close Dot's own Chrome once it is
        unused (:meth:`_close_unused`), as long as the session is open. A thread whose tabs cannot be released, and a
        Chrome that cannot be closed, are logged and tried again at the next round; the other threads are still
        released."""
        while True:
            await asyncio.sleep(_REAP_INTERVAL_S)
            self._let_go_of_values()
            now: float = time.monotonic()
            for thread_id in threads_to_release(self._threads, now - self._config.tab_idle_s, now, self._kept()):
                await self._tidy(partial(self._release_idle, thread_id), "browser_idle_release_failed")
            await self._tidy(self.close_idle_background_tabs, "browser_idle_tabs_close_failed")
            await self._tidy(self._close_strays, "browser_stray_close_failed")
            await self._tidy(self._close_unused, "browser_idle_close_failed")

    async def _release_idle(self, thread_id: str) -> None:
        _log.info("browser_idle_thread_released", thread_id=thread_id)
        await self.release_thread(thread_id)

    async def _tidy(self, work: Callable[[], Awaitable[None]], failed: str) -> None:
        """Do ``work``, a part of what the idle reaper closes, unless the owner holds the Mac from the phone (item
        3773): they may be using one of these tabs, and the next round after the hold does it. A hold asked for
        meanwhile waits for it, ``_TIDY_MOST_S`` at most. A failure is logged under ``failed``, and the next round
        tries again."""
        try:
            with self._owner_hold.admit(self._owner_hold.ticket()):
                async with asyncio.timeout(_TIDY_MOST_S):
                    await work()
        except DesktopInputPaused:
            return
        except Exception:  # noqa: BLE001 - logged with its traceback
            _log.exception(failed, profile=str(self._profile))

    def _let_go_of_values(self) -> None:
        """Forget the values filled into pages that nothing masks any more (item 3829), here as the masks of the process
        do (:data:`dotagent.secrets.FILLED_KEPT_S`)."""
        now: float = time.monotonic()
        filled: frozenset[str] = frozenset(
            thread_id for thread_id, thread in self._threads.items() if any(tab.vault_held for tab in thread.tabs)
        )
        kept: dict[str, dict[str, float]] = values_to_keep(self._vault_values, filled, now)
        if kept == self._vault_values:
            return
        self._vault_values = kept
        held: frozenset[str] = frozenset(value for values in kept.values() for value in values)
        self._vault_secrets = {one: ends for one, ends in self._vault_secrets.items() if ends > now and one in held}
        forget_forms()

    def _unused(self) -> bool:
        """Whether Dot's own Chrome, or the driver left from one the owner quit, has been unused for ``idle_close_s``:
        no chat's step is under way in it, no run at work holds tabs in it, no use that no chat holds is under way
        (:meth:`_in_use`), and nothing used it for that long since it started."""
        config: BrowserConfig = self._config
        if config.mode != "own" or config.idle_close_s == 0 or self._playwright is None or self._closed:
            return False
        if not self._free_now():
            return False
        used: float = max([self._used_at, *(thread.last_used for thread in self._threads.values())])
        return time.monotonic() - used >= config.idle_close_s

    def _free_now(self) -> bool:
        """Whether no work uses Dot's own Chrome at this moment: no chat's step is under way in it, no run at work holds
        tabs in it, and no use that no chat holds is under way (:meth:`_in_use`)."""
        return self._uses == 0 and not threads_in_use(self._threads, self._kept())

    async def _hand_over_when_asked(self) -> None:
        """Let go of Dot's own Chrome when another Dot process asks for its profile (item 1198,
        :meth:`_ask_for_profile`) and no work uses it now (:meth:`_free_now`): a ``dotx run`` beside the daemon, or
        the daemon beside one, would otherwise find the profile held by a Chrome nothing uses until the idle close
        (``idle_close_s``), which also waits while that Chrome's window is in front. A run of this process at work
        keeps it; the asking start then fails and says so. Errors are logged and the watch goes on."""
        while True:
            await asyncio.sleep(_HANDOVER_POLL_S)
            if self._context is None or self._closed or not self._free_now():
                continue
            try:
                if not await asyncio.to_thread(handover_asked, self._profile):
                    continue
                # Not while the owner holds the Mac (item 3773): the one that asks waits, or fails and says so.
                with self._owner_hold.admit(self._owner_hold.ticket()):
                    async with self._launch_lock:
                        if self._context is None or self._closed or not self._free_now():
                            continue
                        await self._let_go()
                _log.info("browser_handed_over", profile=str(self._profile))
            except DesktopInputPaused:
                continue
            except Exception:  # noqa: BLE001 - logged with its traceback
                _log.exception("browser_hand_over_failed", profile=str(self._profile))

    async def _close_unused(self) -> None:
        """Close Dot's own Chrome and stop the driver once they are unused (:meth:`_unused`, item 454), unless its
        window is the one in front, where the owner may be using it. A Chrome left open keeps its memory. The next call
        that needs it starts it again on the same profile; the chats' tabs go with it."""
        if not self._unused():
            return
        chrome: int | None = self._chrome_pid
        if chrome is not None and await asyncio.to_thread(front_pid) == chrome:
            return
        async with self._launch_lock:
            if not self._unused():
                return
            had_chrome: bool = self._context is not None
            await self._let_go()
        _log.info("browser_idle_closed", profile=str(self._profile), chrome=had_chrome)

    @contextlib.contextmanager
    def _in_use(self) -> Iterator[None]:
        """Count a use of Chrome that no chat's tabs hold while it lasts, and as the latest use once it ends, so that
        the idle close (:meth:`_unused`) does not close Chrome under it."""
        self._uses += 1
        try:
            yield
        finally:
            self._uses -= 1
            self._used_at = time.monotonic()

    async def attachment(self) -> Attachment:
        """The Chrome of the user that this session works in; connects first when it is not connected yet."""
        with self._in_use():
            context: BrowserContext = await self._ensure_context()
            browser: Browser | None = self._browser
            if browser is None:
                raise BrowserError(
                    "this session works in Dot's own Chrome, not in the open one", {"mode": self._config.mode}
                )
            return Attachment(browser_version=browser.version, open_tabs=len(context.pages))

    async def live_cookies(self) -> frozenset[tuple[str, str]] | None:
        """The host and name of every cookie Dot's own Chrome holds now (item 278); ``None`` while it does not run, and
        in attach mode, whose Chrome is the owner's own."""
        context: BrowserContext | None = self._context
        if context is None or self.mode != "own":
            return None
        try:
            with self._in_use():
                cookies: list[Cookie] = await context.cookies()
        except PlaywrightError as error:
            raise BrowserError(
                "the cookies of Dot's browser could not be listed",
                {"profile": str(self._profile), "error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)},
            ) from error
        return frozenset((cookie.get("domain", ""), cookie.get("name", "")) for cookie in cookies)

    async def stored_cookie_count(self) -> int:
        """How many cookies Chrome could read from the profile; cookies it cannot decrypt are not counted."""
        try:
            with self._in_use():
                return len(await (await self._ensure_context()).cookies())
        except PlaywrightError as error:
            raise BrowserError(
                "the cookies of the browser profile could not be listed",
                {"profile": str(self._profile), "error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)},
            ) from error

    async def close_idle_background_tabs(self) -> None:
        """Close the background tabs that no call of their chat has had current for ``background_tab_idle_s`` (item
        696), while its run works as well: a page the run went on from. A chat in the middle of a step is left for the
        next round, and so is the tab the owner is showing a task in. The current tab of the chat is told which closed.
        """
        idle_s: float = self._config.background_tab_idle_s
        if idle_s == 0:
            return
        cutoff: float = time.monotonic() - idle_s
        for thread_id, thread in list(self._threads.items()):
            if thread.lock.locked() or not idle_background_tabs(thread, cutoff):
                continue
            async with thread.lock:
                if self._threads.get(thread_id) is not thread:
                    continue
                closed: list[Tab] = await self._close_background(
                    thread, idle_background_tabs(thread, cutoff), "Dot closed it once it stood unused in the background"
                )
            if closed:
                _log.info("browser_idle_background_tabs_closed", thread_id=thread_id, tabs=len(closed))

    async def end_of_run(self, thread_id: str, keep_s: float) -> None:
        """Close the tabs of a chat whose run has ended (items 696 and 2152), but a tab the owner is showing a task in
        (item 423): every one of them when ``keep_s`` is 0, else every one but the current tab, which stays ``keep_s``
        seconds more (a page the owner is to sign in or type a code in, or one they keep to look at) and then closes,
        unless a call of the chat used it meanwhile. Nothing is closed while a run works in the chat. Only the chat's
        own tabs are closed: those of other chats and tasks, at work or not, and the owner's tabs are not touched.
        While the owner holds the Mac from the phone nothing is closed (item 3773): the idle reaper releases the tabs
        once the hold is over and ``keep_s`` is past."""
        for key in [key for key in self._check_tries if key[0] == thread_id]:
            del self._check_tries[key]
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or thread_id in self._kept():
            return
        try:
            with self._owner_hold.admit(self._owner_hold.ticket()):
                await self._close_after_run(thread_id, thread, keep_s)
        except DesktopInputPaused:
            thread.release_at = time.monotonic() + keep_s
            _log.info("browser_run_tabs_kept_for_the_hold", thread_id=thread_id, keep_s=keep_s)

    async def _close_after_run(self, thread_id: str, thread: ThreadTabs, keep_s: float) -> None:
        """:meth:`end_of_run`, once it may close tabs."""
        if keep_s == 0:
            async with thread.lock:
                if self._threads.get(thread_id) is not thread or thread_id in self._kept():
                    return
                await self.release_thread(thread_id)
                _log.info("browser_run_tabs_released", thread_id=thread_id)
                return
        async with thread.lock:
            if self._threads.get(thread_id) is not thread or thread_id in self._kept() or not thread.tabs:
                return
            background: list[Tab] = [tab for index, tab in enumerate(thread.tabs) if index != thread.active]
            closed: list[Tab] = await self._close_background(
                thread, background, "Dot closed it when the run that left it in the background ended"
            )
            thread.release_at = time.monotonic() + keep_s
        if closed:
            _log.info("browser_run_background_tabs_closed", thread_id=thread_id, tabs=len(closed))
        _log.info("browser_run_current_tab_kept", thread_id=thread_id, keep_s=keep_s)

    async def _close_background(self, thread: ThreadTabs, tabs: Sequence[Tab], why: str) -> list[Tab]:
        """Close ``tabs`` of ``thread``, but not its current one, note on the current
        tab what closed and keep it with ``why`` for a run that asks for one of them (item 1209); return the
        tabs closed."""
        current: Tab | None = thread.tabs[thread.active] if thread.tabs else None
        closing: list[Tab] = [tab for tab in tabs if tab is not current]
        for tab in closing:
            url: str = tab.page.url
            await self._close_tab_object(thread, tab)
            note_closed(thread, url, why)
            if current is not None:
                add_note(current, f"closed a tab no longer in use: {short_address(url, _SHOWN_URL_CHARS)}")
        return closing

    async def release_thread(self, thread_id: str) -> None:
        """Close the tabs of a thread that is finished; what waited to be told on its next tab is kept for the
        chat (item 4024), whose next tab carries it."""
        thread: ThreadTabs | None = self._threads.pop(thread_id, None)
        if thread is None:
            return
        if thread.waiting_notes:
            kept: deque[str] = self._kept_waiting_notes.setdefault(thread_id, deque(maxlen=thread.waiting_notes.maxlen))
            kept.extend(thread.waiting_notes)
            thread.waiting_notes.clear()
        for tab in list(thread.tabs):
            await self._close_tab_object(thread, tab)

    # ------------------------------------------------------------------ tabs

    def _on_page(self, page: Page) -> None:
        # Bound as Playwright reports the page: what it raises before Dot knows whose it is is held (item 3993).
        early: EarlyEvents = self._listen_early(page)
        if self._config.mode == "own":
            # Every page of Dot's own Chrome has its requests judged, whoever opened it: a popup whose opener
            # closed itself, or that nobody opened, is a page of Dot's Chrome all the same (item 3971).
            guarding: asyncio.Task[None] = asyncio.create_task(self._guard_quietly(page))
            self._answering.add(guarding)
            guarding.add_done_callback(self._answering.discard)
        task: asyncio.Task[None] = asyncio.create_task(self._adopt_popup(page, early, self._front_before))
        self._adopting.add(task)
        task.add_done_callback(self._adopting.discard)

    def _listen_early(self, page: Page) -> EarlyEvents:
        early: EarlyEvents = EarlyEvents(page)
        self._early[page] = early
        page.on("close", self._forget_early)
        return early

    def _forget_early(self, page: Page) -> None:
        # A page that closes itself before Dot knows whose it is keeps what it raised until that is decided: a tab
        # opened only to start a download, then closed, still has the download saved for its chat (item 4012). Once
        # decided no tab of a chat, or a tab now, nothing is held for a decision any more and it is forgotten here.
        early: EarlyEvents | None = self._early.get(page)
        if early is None or early.taken or early.decided:
            self._early.pop(page, None)

    async def _on_context_dialog(self, dialog: Dialog) -> None:
        """A dialog of any page of the context. Listening here keeps Playwright from answering a dialog by itself
        before a page's own listeners are bound (a popup's, as it loads, item 3993): each is then for the page's own
        listeners (:meth:`_listen_early`, :func:`attach_handlers`). One Playwright names no page for has none, and in
        Dot's own Chrome is answered here, since a page with a dialog up holds up every script put into the whole
        browser. In the Chrome of the user it may be their question, and nothing put into the whole browser waits
        on it any more (item 4050): it is left standing, unlogged, unless a tab of Dot's has a popup Chrome made
        for it that Playwright has not reported yet (:attr:`Tab.unreported`): a question that popup raises, its
        opener's script calling ``alert`` on it while it loads, is named no page for either, and left standing it
        held the click that opened it and the popup with it. Such a question, a leave-site one apart, is answered
        here as where nothing listens; a question of the owner's own popup raised in that same while is answered
        too, which ``docs/safety.md`` says."""
        if dialog.page is not None:
            return
        if self._config.mode == "own" or (
            dialog.type != "beforeunload"
            and any(tab.unreported for thread in self._threads.values() for tab in thread.tabs)
        ):
            await answer_unowned_dialog(dialog)

    async def _adopt_popup(self, page: Page, early: EarlyEvents, front: _FrontBefore | None) -> None:
        """A page that a tab of ours opened belongs to the same thread; any other new page is not ours to touch, but
        for a page of Dot's own Chrome with no opener of ours, which is held to the page rules where it landed
        (:meth:`_hold_orphan`). Playwright names no opener for a popup whose opener closed itself; Chrome still names
        the tab before it in the chain (:func:`page_family`), and that tab's thread takes the popup in (item 3971).
        Where the opener is gone and Chrome names none, the popup is known by what was noted when Chrome made it (item
        3993). One whose thread let go of it meanwhile is closed (:meth:`_close_let_go`). Chrome says nothing of a
        popup that has closed itself already: its opener alone then says whose it is, so that what it began (a
        download, item 4012) reaches its chat, and one that names none is let go of here."""
        opener: Page | None = None
        lost: Exception | None = None
        try:
            opener = await page.opener()
        except Exception as error:
            if popup_fate(error, page.is_closed()) is None:
                raise
            lost = error
        by_opener: tuple[ThreadTabs, Tab] | None = self._owner_of(opener) if opener is not None else None
        target: str | None = None
        opener_id: str | None = None
        # Nothing is remembered before a first tab of ours: there is nothing to ask Chrome about then.
        if self._lineages:
            target, opener_id = await page_family(page)
        try:
            if early.taken:
                return  # a tab by now: Dot made it, and has it
            if by_opener is None:
                by_opener = self._owner_by_target(opener_id)
            lineage: Lineage | None = self._lineage_of(target, opener_id, by_opener) or self._pressed_open(page)
            if lineage is None:
                if lost is not None:
                    # No chat's, and its opener could not be asked: nothing is held for a decision any more. In the
                    # Chrome of the user its questions are the user's, and are left (item 4050).
                    self._early.pop(page, None)
                    if self._config.mode == "attach":
                        early.leave()
                    else:
                        await early.answer()
                    self._popup_lost(lost, page, None)
                    return
                await self._hold_orphan(page, early)
                return
            self._return_front(front)
            if not self._lives(lineage):
                await self._close_let_go(page)
                return
            opener_tab: Tab | None = None if by_opener is None or by_opener[0] is not lineage.thread else by_opener[1]
            await self._take_in(page, lineage, opener_tab)
        finally:
            self._popup_reported(target)

    def _popup_reported(self, target: str | None) -> None:
        """Playwright has reported the popup Chrome made as ``target`` and it is decided: no tab waits for it any
        more, whoever opened it. Cleared from every tab, not only the opener's thread: a popup whose opener
        Playwright cannot name, or whose lineage is another thread's, otherwise stays ``unreported`` for its whole
        life, and a question of the owner's that Playwright names no page for would be answered meanwhile
        (item 4050)."""
        if target is None:
            return
        for thread in self._threads.values():
            for tab in thread.tabs:
                if target in tab.born:
                    tab.born.discard(target)
                    tab.born_changed.set()
                tab.unreported.discard(target)

    def _lineage_of(
        self, target: str | None, opener_id: str | None, by_opener: tuple[ThreadTabs, Tab] | None
    ) -> Lineage | None:
        """Whose a new tab is, ``None`` when it is not of a tab of ours. What was noted of the tab itself as Chrome
        made it comes first: Chrome names another tab as its opener once the first one closed. Then the open tab that
        opened it, then the remembered one."""
        born: Lineage | None = self._lineages.of(target)
        if born is not None:
            return born
        if by_opener is not None:
            return Lineage(by_opener[0], by_opener[0].cleaned)
        return self._lineages.of(opener_id)

    def _pressed_open(self, page: Page) -> Lineage | None:
        """Whose tab a page of Dot's own Chrome with no opener is that came up right after the owner pressed one from
        the screen with a modifier: Chrome opens the link in a tab of its own then, and names nobody for it."""
        lineage, pressed_at = self._owner_pressed
        fresh: bool = time.monotonic() - pressed_at < _PRESSED_OPEN_S
        return lineage if fresh and self._config.mode == "own" and _judged_in_frame(page.url) else None

    def _lives(self, lineage: Lineage) -> bool:
        """Whether the thread of ``lineage`` still is the chat's, with no tabs made clean since."""
        return lineage.cleaned == lineage.thread.cleaned and any(
            held is lineage.thread for held in self._threads.values()
        )

    async def _take_in(self, page: Page, lineage: Lineage, opener_tab: Tab | None) -> None:
        """A popup of a tab of ours joins that tab's thread. A popup that closes itself while this runs (a sign-in
        callback, or a tab opened only to start a download) is a note, not an error, and what it began before it was
        a tab is still saved for the chat, noted on the tab that is still open (item 4012); one taken in on a URL
        the rules forbid is reset at once (:meth:`_leave_refused_popup`). ``opener_tab`` is None once the tab that
        opened it is gone (item 3993): what would be noted on it is noted on the thread's current tab."""
        thread: ThreadTabs = lineage.thread
        tab: Tab = Tab(page=page, lineage=lineage, kin=True)
        login: LoginHeld | None = lineage.login or (_login_held(opener_tab) if opener_tab is not None else None)
        if login is not None:
            # Chrome gives the window a copy of what the tab it opened from keeps for each site, and a page may give it
            # more (item 4459).
            tab.holds_login = login.shown
            tab.filled_values |= login.values
            tab.kept_in |= login.kept_in
            _note_storage(tab, page.frames)
        current: Tab | None = thread.tabs[thread.active] if thread.tabs else None
        told: Tab | None = opener_tab if opener_tab is not None else current
        # Whatever becomes of it, the tab is no longer on its way to the opener's thread: a step that waits for it ends
        # (the review's S1), also when registering it failed once Chrome had told its id.
        try:
            try:
                downloads: list[Download] = await self._register(tab)
            except Exception as error:  # noqa: BLE001 - _popup_lost raises it unless the page or the browser is gone
                self._popup_lost(error, page, told)
                return
            await _note_first_page(tab)
            if not self._lives(lineage):
                # The chat let go of it while it was registered (item 697): its tabs were made new for a login, given
                # back clean to the owner or released. What it began is cancelled, as before it was registered
                # (item 4012), not saved for a chat that is clean or gone now.
                await cancel_held(downloads)
                await self._close_let_go(page)
                return
            if page.url in _NEVER_LANDED:
                # Its first page was a file: Chrome closes a tab opened so, and leaves a window (item 4455).
                await self._close_let_go(page)
            if page.is_closed():
                still_open: Tab | None = _tab_to_tell(thread, told)
                if still_open is not None:
                    self._save_held(still_open, downloads, thread)
                    add_note(still_open, closed_popup_note(page.url))
                else:
                    # No tab of the chat is left to note it on (item 4017): the file is saved all the same, and
                    # what would be noted waits for the chat's next tab.
                    thread.waiting_notes.append(closed_popup_note(page.url))
                    self._save_held(tab, downloads, thread)
                return
            self._save_held(tab, downloads, thread)
            if opener_tab is None:
                # Its opener is gone: a script may have run in it, which a thread left with no tab has forgotten.
                thread.scripted |= thread.ever_scripted
            thread.tabs.append(tab)
            # The tab it was to be told on may have closed while this one was registered.
            noted: Tab = _tab_to_tell(thread, told) or tab
            _tell_waiting_notes(thread, noted)
            add_note(noted, f"a new tab opened as tab {len(thread.tabs)}")
            # During a hold the page is the owner's own: the next tab brings the count down again, and the next read or
            # step of the tab asks again whether it may be there (item 3773).
            with contextlib.suppress(DesktopInputPaused), self._owner_hold.unless_held():
                await self._enforce_cap(thread)
                await self._leave_refused_popup(noted, tab)
        finally:
            if opener_tab is not None:
                taken_in(opener_tab, tab)

    async def _close_let_go(self, page: Page) -> None:
        """Close a popup of a thread that let go of it: released, or its tabs made clean since. A page a script of the
        run may have reached is not taken into a chat that is clean now; it closes, as its opener did."""
        early: EarlyEvents | None = self._early.pop(page, None)
        if early is not None:
            await early.drop()
        try:
            with self._owner_hold.unless_held():
                await self._discard(page)
        except DesktopInputPaused:
            self._strays.add(page)  # closed by the reaper once the hold is over

    async def _leave_refused_popup(self, opener: Tab, tab: Tab) -> None:
        """Reset ``tab``, a popup taken in on a URL the rules forbid, to a blank page, and say so on its opener (item
        554). Chrome tells of a popup only once its page answered (:func:`watch_births`), so in Dot's own Chrome the
        hops of its first redirect were sent before its guard was up (nothing of what they answered is read), and the
        Chrome of the user holds no request at all. Every read of the tab checks it again
        (:meth:`_enforce_landing`); a popup that closed meanwhile has nothing left to reset."""
        try:
            await self._enforce_landing(tab)
        except ForbiddenUrlError as refused:
            address: str = short_address(self._shown_to(opener.page, refused.url), _SHOWN_URL_CHARS)
            add_note(
                opener,
                f"the new tab went to a URL that may not be opened ({address}: {refused.reason}); it was reset to a "
                "blank page",
            )
        except (BrowserError, PlaywrightError) as error:
            if tab.page.is_closed():
                return
            _log.warning(
                "browser_popup_unchecked",
                url=truncate_middle(self._shown(tab.page.url), _LAUNCH_ERROR_CHARS),
                error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
            )

    def _keeps_front(self) -> bool:
        """Whether Dot gives the front of the Mac back when its own Chrome takes it (item 118): a visible window that
        may not be raised, whose process is known."""
        config: BrowserConfig = self._config
        return config.mode == "own" and not config.headless and not config.raise_window and self._chrome_pid is not None

    async def _note_front(self) -> None:
        """Bind the application we see before acting to the owner-control generation of that observation."""
        self._front_before = None
        chrome = self._chrome_pid
        if not self._keeps_front() or chrome is None or (permit := focus_permit(self._owner_hold)) is None:
            return
        if (pid := await asyncio.to_thread(front_pid)) is not None:
            self._front_before = _FrontBefore(pid, chrome, permit)

    def _return_front(self, before: _FrontBefore | None) -> None:
        """Give focus back beside popup adoption, using only the intent captured when the page arrived."""
        if (
            before is None
            or not self._keeps_front()
            or before.chrome_pid != self._chrome_pid
            or before.app_pid == before.chrome_pid
        ):
            return
        task = asyncio.create_task(
            run_focus(lambda stop: return_front(before.app_pid, before.chrome_pid, before.permit, stop))
        )
        self._front_returns.add(task)
        task.add_done_callback(self._front_returns.discard)

    def _popup_lost(self, error: Exception, page: Page, opener_tab: Tab | None) -> None:
        """Account for a popup that could not be adopted; an error that is neither a closed page nor a gone browser is
        raised as it is."""
        fate: PopupFate | None = popup_fate(error, page.is_closed())
        if fate is None:
            raise error
        if fate == "closed":
            _log.info("browser_popup_closed_itself", url=truncate_middle(page.url, _LAUNCH_ERROR_CHARS))
            if opener_tab is not None:
                add_note(opener_tab, closed_popup_note(page.url))
            return
        _log.warning("browser_popup_not_adopted", error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS))

    def _owner_of(self, page: Page) -> tuple[ThreadTabs, Tab] | None:
        for thread in self._threads.values():
            for tab in thread.tabs:
                if tab.page is page:
                    return thread, tab
        return None

    def _owner_by_target(self, target: str | None) -> tuple[ThreadTabs, Tab] | None:
        """The thread and tab that have Chrome's id ``target``, when that tab is one of ours; ``None`` when no thread
        holds it, as for a tab the owner opened."""
        for thread in self._threads.values():
            for tab in thread.tabs:
                if tab.target_id == target:
                    return thread, tab
        return None

    def _orphan_refusal(self, page: Page, landed: str) -> UrlVerdict | None:
        """Why the page ``page`` landed on may not be there, ``None`` when it may: Chrome's error page for a request
        the rules refused is left as a tab taken in on one is left, and a page where it may be is over any refusal
        on the way there. A refusal is kept until the page was reset, so that a reset that failed is tried again."""
        if landed.startswith(_ERROR_PAGE):
            if page not in self._refusals:
                return None
            return UrlVerdict(allowed=False, reason="the request was refused")
        verdict: UrlVerdict = request_verdict(landed, True, (), self._config.blocked_hosts, self._server)
        if verdict.allowed:
            self._refusals.pop(page, None)
            return None
        return verdict

    async def _hold_orphan(self, page: Page, early: EarlyEvents) -> None:
        """Hold a page of Dot's own Chrome that no thread holds, and Chrome names no opener of ours for, to the page
        rules where it landed (item 3971): registered as a tab is, and reset to a blank page when it landed on a URL
        no page may be on, as a popup taken in is (:meth:`_leave_refused_popup`). Its requests are judged already,
        whoever opened it (:meth:`_on_page`); what was missing is the landing, which the hops of its first redirect
        can reach before its guard is up. It is not taken into a thread, and closed only when it cannot be reset
        (:meth:`_close_unreset`): the owner may have opened it in that Chrome, or had it handed there, and the way
        back of a sign-in is let through as it is for a tab no run drives (item 448). ``browser.allowed_hosts`` is
        not read: that list is for the pages a run opens, and a sign-in the owner is making there is not one. In the
        Chrome of the user such a page is the owner's own tab, and is not touched: its dialogs wait for the owner
        (item 4050). A blank page is left alone: a tab Dot is making for a thread or a quiet read is one,
        and is registered by whoever made it; one the owner then sends somewhere is no orphan either, so its downloads,
        dialogs and cookie banners are not held as a tab's are, though its requests are judged as every page of that
        Chrome's are. Where it landed is asked again on every navigation of its main frame
        (:meth:`_on_orphan_navigated`): a hop that commits only after this first check, slow or on a timer, is
        reset then, and a later navigation of the owner's to a page where it may be, the way back of a sign-in
        among them, is left."""
        if page in self._orphans:
            return
        if page.is_closed():
            # No chat's, and gone: what it raised is let go of, not held for a decision that has been made. A
            # download it began is dropped with it, not saved for a chat it never named (item 4017): say so.
            _log.info("browser_unowned_page_closed_itself", url=truncate_middle(page.url, _LAUNCH_ERROR_CHARS))
            self._early.pop(page, None)
            if self._config.mode == "attach":
                if not early.decided:
                    early.leave()
            else:
                await early.answer()
            return
        if self._config.mode != "own":
            # The owner's own tab: its questions wait for them (item 4050). A page already decided Dot's, a
            # quiet read's, keeps the answering it was given.
            if not early.decided:
                early.leave()
            return
        # Chrome was asked who opened it in between: a tab Dot was making then is its thread's by now.
        if self._owner_of(page) is not None:
            return
        landed: str = page.url
        if not landed.startswith(_ERROR_PAGE) and not _judged_in_frame(landed):
            await early.answer()
            return
        tab: Tab = Tab(page=page)
        self._orphans[page] = tab
        page.on("framenavigated", partial(self._on_orphan_navigated, page))
        try:
            downloads: list[Download] = await self._register(tab)
        except Exception as error:  # noqa: BLE001 - _popup_lost raises it unless the page or the browser is gone
            self._popup_lost(error, page, None)
            return
        self._save_held(tab, downloads, None)
        await self._check_orphan(page)

    def _on_orphan_navigated(self, page: Page, frame: PlaywrightFrame) -> None:
        """An orphan's main frame landed somewhere new: ask where, as when it was first held. A frame of its page
        is not its landing, and the blank page a reset leaves is asked and left, so a reset starts no next one."""
        if frame is not page.main_frame or page not in self._orphans:
            return
        checking: asyncio.Task[None] = asyncio.create_task(self._check_orphan(page))
        self._answering.add(checking)
        checking.add_done_callback(self._answering.discard)

    async def _check_orphan(self, page: Page) -> None:
        """Reset an orphan that landed on a URL no page may be on to a blank page, and say so in the log; one
        where it may be is left, the way back of a sign-in among them (:meth:`_orphan_refusal`). Asked when the
        orphan is first held and on every later landing of its main frame, so a hop that commits after the
        first check is caught by the next. One check at a time a page: where it is is read again after every
        reset, so a landing that commits while one runs is seen, also when that reset failed. One that cannot be
        reset in ``_ORPHAN_RESET_TRIES`` is closed (item 3993)."""
        if page in self._orphan_checking:
            return
        self._orphan_checking.add(page)
        failed: int = 0
        try:
            while page in self._orphans and not page.is_closed():
                landed: str = page.url
                if landed in _BLANK_URLS or (not landed.startswith(_ERROR_PAGE) and not _judged_in_frame(landed)):
                    return
                verdict: UrlVerdict | None = self._orphan_refusal(page, landed)
                if verdict is None:
                    return
                try:
                    await self._blank_refused(page)
                except DesktopInputPaused:
                    return  # the owner holds the Mac: the page is theirs meanwhile (item 3773)
                except (BrowserError, PlaywrightError) as error:
                    if page.is_closed():
                        return
                    failed += 1
                    _log.warning(
                        "browser_unowned_page_unchecked",
                        url=truncate_middle(self._shown(page.url), _LAUNCH_ERROR_CHARS),
                        tries=failed,
                        error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
                    )
                    if failed == _ORPHAN_RESET_TRIES:
                        await self._close_unreset(page)
                        return
                    continue
                self._refusals.pop(page, None)
                _log.info(
                    "browser_unowned_page_reset",
                    url=truncate_middle(self._shown(landed), _LAUNCH_ERROR_CHARS),
                    reason=verdict.reason,
                )
        finally:
            self._orphan_checking.discard(page)

    async def _close_unreset(self, page: Page) -> None:
        """Close an orphan on a URL no page may be on that could not be reset; while the owner holds the Mac it is
        theirs, and the next landing asks again."""
        try:
            with self._owner_hold.unless_held():
                await self._close_page(page)
        except DesktopInputPaused:
            return
        except (BrowserError, PlaywrightError) as error:
            _log.warning("browser_unowned_page_not_closed", error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS))

    def _download_limits(self) -> DownloadLimits:
        return DownloadLimits(
            max_bytes=self._config.download_max_mb * 1024 * 1024,
            quota_bytes=self._config.download_quota_mb * 1024 * 1024,
            refuses=self._refuses_file,
        )

    def _refuses_file(self, url: str) -> str:
        """Why nothing is kept of a file that came from ``url``, "" when it may be: a file is held to the rules a page
        is (item 4455), and what a page made itself (``blob:``, ``data:``) came from no server."""
        config: BrowserConfig = self._config
        verdict: UrlVerdict = request_verdict(
            url, _judged_in_frame(url), config.allowed_hosts, config.blocked_hosts, self._server
        )
        return "" if verdict.allowed else verdict.reason

    def _save_held(self, tab: Tab, downloads: Sequence[Download], thread: ThreadTabs | None) -> None:
        """Save downloads a page began before it was a tab, noted on ``tab``: the tab itself, or the tab of its chat
        that is still open when it closed itself (item 4012). ``thread`` is the chat the note belongs to, ``None``
        for a page no chat holds. The tab to tell is picked before the file saves, so one that closes while it
        saves would keep the note unread (item 4024): what is still unread on it once the saving ends moves to a
        tab the chat has by then, or waits for its next one (item 4017), also when its tabs were released meanwhile.
        Clearing the closed tab as the notes move keeps each told once, however many savings end together."""
        thread_id: str | None = next((name for name, held in self._threads.items() if held is thread), None)
        for download in downloads:

            async def save_one(held: Download = download) -> None:
                await save_held(tab, self._downloads, self._download_limits(), held)
                if thread is None or not tab.notes:
                    return
                current: ThreadTabs | None = self._threads.get(thread_id) if thread_id is not None else thread
                if current is not None and tab in current.tabs and not tab.page.is_closed():
                    return  # the chat still reads this tab's notes where they are
                notes: list[str] = tab.notes[:]
                tab.notes.clear()
                open_tab: Tab | None = _tab_to_tell(current, None) if current is not None else None
                for text in notes:
                    if open_tab is not None:
                        add_note(open_tab, text)
                    elif current is not None:
                        current.waiting_notes.append(text)
                    elif thread_id is not None:
                        kept: deque[str] = self._kept_waiting_notes.setdefault(
                            thread_id, deque(maxlen=thread.waiting_notes.maxlen)
                        )
                        kept.append(text)

            # A task, as Playwright's own handler of a download is: the tab does not wait for the file.
            saving: asyncio.Task[None] = asyncio.create_task(save_one())
            self._answering.add(saving)
            saving.add_done_callback(self._answering.discard)

    async def _register(self, tab: Tab) -> list[Download]:
        """Bind ``tab``'s handlers and set the page up as a tab; return the downloads it began before it was one,
        for the caller to save or cancel once it knows whether the chat still has the tab (item 4012). A page that
        closes itself while this runs has no setup left to do: its downloads are returned all the same, not lost
        with the error the closed page answers. Setup that fails any other way disposes of them here instead
        (:meth:`_dispose_held`, item 4017), since no caller is handed them then."""
        page: Page = tab.page
        # The holding listeners go as the tab's are bound, with no wait between: nothing is heard twice (item 3993).
        early: EarlyEvents | None = self._early.pop(page, None)
        dialogs, downloads = early.take() if early is not None else ([], [])
        try:
            attach_handlers(tab, self._downloads, self._download_limits())
            page.on("framenavigated", partial(_on_later_page, tab))
            page.on("request", partial(_on_sent, tab))
            page.on("close", partial(self._on_page_closed, tab))
            # A page with a dialog up answers nothing of what is asked of it below, so what it raised is answered first.
            await answer_held(tab, dialogs)
            if self._config.mode == "own" and (self._config.download_max_mb > 0 or self._config.download_quota_mb > 0):
                await watch_downloads(tab)
            await watch_births(tab, self._note_birth)
            if tab.lineage is not None:
                self._lineages.note(tab.target_id, tab.lineage)
            if self._config.mode == "attach":
                self._dot_targets.add(tab.target_id)
                await self._write_ledger()
                # Every tab of Dot's carries the payment guard alone (item 4050), its current document too, once
                # a script has run in this connection: a popup that redirected, or one no opener guard reached, is
                # not left to the next script. Before any script no tab of Dot's has it, as none had before the
                # first script when the guard was the context's. A guard that cannot go in now (a page that does
                # not answer within the limit) is logged and tried again by the next script, which fails until it
                # is in; the tab is not lost over it, and no other chat waits on this page.
                if self._script_ran:
                    await self._guard_at_take_in(page)
                await keep_focused(page)
            else:
                await self._guard_hops(page)
            if self._config.decline_cookie_banners:
                await install_consent_handler(page)
        except (BrowserError, PlaywrightError) as error:
            if not page.is_closed():
                self._dispose_held(tab, downloads)
                raise
            _log.info(
                "browser_tab_closed_during_setup",
                url=truncate_middle(page.url, _LAUNCH_ERROR_CHARS),
                error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
            )
        except BaseException:
            self._dispose_held(tab, downloads)
            raise
        return downloads

    async def _guard_at_take_in(self, page: Page) -> None:
        """Put the payment guard into a tab taken in after a script has run (item 4050), its current document
        too. A guard that cannot go in now (a page that does not answer within the limit) is logged and tried
        again by the next script, which fails until it is in; the tab is not lost over it, and no other chat
        waits on this page."""
        try:
            await self._guard_page(page, _GUARD_PUT_TIMEOUT_S)
            await put_in_every_frame([page], PAYMENT_GUARD_SCRIPT, _GUARD_PUT_TIMEOUT_S)
        except (BrowserError, PlaywrightError) as error:
            if page.is_closed():
                raise
            _log.warning(
                "browser_payment_guard_not_put_in",
                url=truncate_middle(page.url, _LAUNCH_ERROR_CHARS),
                error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
            )

    def _dispose_held(self, tab: Tab, downloads: Sequence[Download]) -> None:
        """Downloads a tab began before it was one, when its setup failed and no caller is handed them (item
        4017): saved when the page is still open and the tab still the chat's, noted where the chat can be told
        (a tab it has, or its next one), and cancelled otherwise. A page no chat holds is cancelled too (item
        4024): its setup failed, so it was never held to the page rules, and no chat could be told of the file."""
        if not downloads:
            return
        lineage: Lineage | None = tab.lineage
        if tab.page.is_closed() or lineage is None or not self._lives(lineage):
            cancelling: asyncio.Task[None] = asyncio.create_task(cancel_held(downloads))
            self._answering.add(cancelling)
            cancelling.add_done_callback(self._answering.discard)
            return
        open_tab: Tab | None = _tab_to_tell(lineage.thread, None)
        self._save_held(open_tab if open_tab is not None else tab, downloads, lineage.thread)

    def _note_birth(self, tab: Tab, target: str, opener: str) -> None:
        """Remember the tab Chrome just made for one of ours as of that one's thread (item 3993): once the opener
        closed, Chrome names another, or none. ``tab`` is told of every new tab, whoever opened it."""
        if opener == tab.target_id:
            tab.kin = True
        if tab.lineage is not None and opener == tab.target_id:
            self._lineages.note(tab.target_id, tab.lineage)
        lineage: Lineage | None = self._lineages.of(opener)
        if lineage is not None:
            self._lineages.note(target, replace(lineage, login=None))
        born: Lineage | None = self._lineages.of(target)
        if opener == tab.target_id and born is not None and born.login is None:
            # Another tab may have told of it first; what the opener holds now, the opener alone knows (item 4459).
            self._lineages.renew(target, replace(born, login=_login_held(tab)))

    def _made_clean(self, thread: ThreadTabs) -> None:
        """The tabs ``thread`` has now are clean of the scripts that ran in it (items 554 and 697); a tab an earlier
        one opened does not join them (item 3993)."""
        thread.made_clean()
        for tab in thread.tabs:
            tab.lineage = Lineage(thread, thread.cleaned)
            self._lineages.renew(tab.target_id, tab.lineage)

    def _on_page_closed(self, tab: Tab, _page: Page) -> None:
        # A tab Chrome made for this one is no longer on its way to this tab's thread: the thread of the tab the
        # chain began in takes it in, or it is held where it landed (item 3971). A step waiting for it ends.
        tab.born.clear()
        tab.born_changed.set()
        if tab.target_id in self._dot_targets:
            self._dot_targets.discard(tab.target_id)
            writing: asyncio.Task[None] = asyncio.create_task(self._write_ledger())
            self._ledger_writes.add(writing)
            writing.add_done_callback(self._ledger_writes.discard)
        self._refusals.pop(tab.page, None)
        # What was kept out of addresses for this tab goes with it: another tab at the same origin is held to nothing.
        self._kept_out.pop(tab.page, None)
        self._stopped_presses.pop(tab.page, None)
        self._payment_guarded_pages.discard(tab.page)
        self._page_guard_locks.pop(tab.page, None)
        self._guard_listening_pages.discard(tab.page)
        self._orphans.pop(tab.page, None)
        for thread in self._threads.values():
            if tab in thread.tabs:
                # A tab Dot closes has left its thread by now: one still in it was closed by its page or in Chrome.
                thread.remove(tab)
                note_closed(thread, tab.page.url, "its page closed it, or it was closed in Chrome")
                if not thread.tabs:
                    thread.emptied_at = time.monotonic()
                return

    def _take_initial_page(self) -> Page | None:
        """The blank tab Chrome starts with, once, so that what is opened first does not leave it behind."""
        while self._initial_pages:
            page: Page = self._initial_pages.pop(0)
            if not page.is_closed() and page.url in _BLANK_URLS:
                return page
        return None

    async def _create_tab(self, thread: ThreadTabs) -> Tab:
        context: BrowserContext = await self._ensure_context()
        async with self._tab_lock:
            page: Page | None = self._take_initial_page()
            if page is None:
                try:
                    page = await self._new_tab(context)
                except PlaywrightError as error:
                    raise BrowserError(
                        "opening a tab failed", {"error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)}
                    ) from error
            tab: Tab = Tab(page=page, lineage=Lineage(thread, thread.cleaned))
            try:
                downloads: list[Download] = await self._register(tab)
            except BaseException:
                # No thread holds the tab yet: closed here, it is not left open in Chrome (the review of every module).
                await self._discard(page)
                raise
            self._save_held(tab, downloads, thread)
            if page.is_closed():
                # Closed while it was registered, as registering it would have failed before item 4012.
                raise BrowserError("opening a tab failed", {"error": "the tab closed itself while it was opened"})
            if thread.tabs_lost:
                thread.tabs_lost = False
                add_note(tab, TABS_LOST)
            _tell_waiting_notes(thread, tab)
            thread.tabs.append(tab)
            thread.active = len(thread.tabs) - 1
        await self._enforce_cap(thread)
        return tab

    async def _current_tab(self, thread: ThreadTabs) -> Tab:
        for tab in [candidate for candidate in thread.tabs if candidate.page.is_closed()]:
            thread.remove(tab)
        if not thread.tabs:
            return await self._create_tab(thread)
        return thread.tabs[thread.active]

    async def _enforce_cap(self, thread: ThreadTabs) -> None:
        while len(thread.tabs) > self._config.max_tabs:
            keep: Tab = thread.tabs[thread.active]
            victim: Tab = next(tab for tab in thread.tabs if tab is not keep)
            add_note(keep, f"closed the oldest background tab to stay within max_tabs={self._config.max_tabs}")
            url: str = victim.page.url
            await self._close_tab_object(thread, victim)
            note_closed(thread, url, f"Dot closed it to stay within max_tabs={self._config.max_tabs}")

    async def _close_tab_object(self, thread: ThreadTabs, tab: Tab) -> None:
        if tab in thread.tabs:
            thread.remove(tab)
        await self._discard(tab.page)

    @asynccontextmanager
    async def _locked(self, thread_id: str, *, opens: bool = False) -> AsyncIterator[ThreadTabs]:
        """The thread's lock, with the browser connected. A call that works in the thread's tabs finds them gone when
        Chrome quit or crashed under them (item 1297) and is told so once, rather than meeting a new blank tab where its
        page was; one that ``opens`` a page of its own (``browser_open``, ``browser_new_tab``) goes on in a new tab,
        which carries the note."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None:
            thread = ThreadTabs()
            # What waited to be told before the chat's tabs were released (item 4024) waits on this record now.
            thread.waiting_notes.extend(self._kept_waiting_notes.pop(thread_id, ()))
            self._threads[thread_id] = thread
        async with thread.lock:
            await self._ensure_context(self._unattended(thread_id))
            if thread.tabs_lost and not opens:
                thread.tabs_lost = False
                raise BrowserError(TABS_LOST, {})
            await self._note_front()
            playwright: Playwright | None = self._playwright
            thread.last_used = time.monotonic()
            # A tab a run kept for the owner is the chat's again once a call of it works there (item 2152): the end of
            # that call's run decides when it closes.
            thread.release_at = 0.0
            browser: Browser | None = self._browser
            try:
                yield thread
            except Exception as error:
                # The Chrome of the user went away under the step (item 341): one clear line instead of what
                # Playwright says of a closed target.
                if browser is not None and browser is not self._browser and self._lost:
                    raise BrowserError(
                        f"{CHROME_RESTARTED} while this step ran; the next step connects again: click Allow when "
                        "Chrome asks",
                        {"error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)},
                    ) from error
                if playwright is None or not driver_lost(error):
                    raise
                async with self._launch_lock:
                    await self._discard_driver(playwright)
                raise connection_broke(error) from error
            finally:
                thread.last_used = time.monotonic()
                if thread.tabs:
                    thread.tabs[thread.active].last_used = thread.last_used

    @asynccontextmanager
    async def _acting(self, thread_id: str, *, opens: bool) -> AsyncIterator[ThreadTabs]:
        """:meth:`_locked` for a call that changes what a page shows: refused while the owner holds the Mac from the
        phone, and waited for to its end by a hold asked for meanwhile (item 3773). Playwright waits for a control
        before it presses it, and nothing can call that press back, so a hold given after some seconds could still see
        it land; the steps not begun are refused, so what is waited for is one of them. Asked before Chrome is started
        for it, and again under the chat's lock, which it may have waited for."""
        self._owner_hold.ticket()
        async with self._locked(thread_id, opens=opens) as thread:
            with self._owner_hold.admit(self._owner_hold.ticket()):
                yield thread

    @asynccontextmanager
    async def _scripting(self, thread_id: str) -> AsyncIterator[ThreadTabs]:
        """:meth:`_acting` for a script, which may run for minutes and cannot be stopped once it has begun: a hold waits
        for it as for a desktop input, five seconds at most, and one that has not begun by then is refused."""
        self._owner_hold.ticket()
        async with self._locked(thread_id) as thread:
            with self._owner_hold.working(self._owner_hold.ticket(), WorkerStop()):
                yield thread

    def _still_ours(self) -> None:
        """Raise when a hold was asked for since the call began: asked right before what cannot be called back."""
        self._owner_hold.ticket()

    async def _blank_refused(self, page: Page) -> None:
        """:meth:`_blank` for a page at a URL the rules forbid; raises while the owner holds the Mac from the phone: the
        page they are on is not taken from them, and nothing of it is read (item 3773)."""
        with self._owner_hold.unless_held():
            await self._blank(page)

    # ------------------------------------------------------------------ observation

    async def _let_commit(self, tab: Tab) -> None:
        """Let a navigation that is under way commit."""
        try:
            await asyncio.wait_for(tab.nav_idle.wait(), timeout=self._config.navigation_timeout_s)
        except TimeoutError:
            add_note(tab, _STILL_LOADING)

    async def _settle(self, tab: Tab) -> None:
        """Let a navigation that is under way commit, then wait for a quiet DOM. While one is under way the page is
        asked first whether it answers at all (item 2079): the wait for the commit and the one for the page to answer
        took a bound each, so a stuck tab was said only after twice ``navigation_timeout_s``, past the limit of the
        tool that waited (``browser_snapshot``'s 45 s), which then cut it with no word of what was wrong."""
        if tab.page.is_closed():
            return
        config: BrowserConfig = self._config
        if not tab.nav_idle.is_set():
            await tab_answers(tab.page, _ms(config.navigation_timeout_s))
        await self._let_commit(tab)
        await wait_dom_quiet(tab.page, config.settle_quiet_ms, config.settle_max_ms, _ms(config.navigation_timeout_s))

    async def _settle_acted(self, tab: Tab) -> str | None:
        """Settle the page after a step, a script or an upload that already went through (the review of every module,
        2026-10-28): a page that does not settle in time is said, not raised, since what was done is done, and a run
        told only that the call failed did it again (a submit, a post, a like). A forbidden address still raises."""
        try:
            await self._settle(tab)
        except ForbiddenUrlError:
            raise
        except BrowserError as error:
            _log.info("browser_unsettled_after_action", error=error.message, url=truncate_middle(tab.page.url, 200))
            return _UNSETTLED
        return None

    async def _viewport(self, tab: Tab) -> Viewport:
        """The page area the model sees, in CSS pixels: the configured size in Dot's own Chrome at 100 %, what the page
        measures where it fills its window (item 354), is drawn larger or smaller (item 358: 1280 by 860 at 125 % is
        1024 by 688) or is in the open Chrome."""
        config: BrowserConfig = self._config
        if tab.viewport is not None:
            return tab.viewport
        if config.mode == "own" and not config.fit_window and config.zoom == _UNZOOMED:
            return Viewport(width=config.viewport_width, height=config.viewport_height)
        return await measure_viewport(tab.page)

    async def _read_held[T](self, tab: Tab, read: Callable[[], Awaitable[T]]) -> T:
        """What ``read`` gives of the page of ``tab``, with the URL rules held on either side of it (item 554): a page
        that went to a URL they forbid before the read is left first, and one that went there while it was read fails
        the call, so that nothing read of it is shown."""
        await self._enforce_landing(tab)
        result: T = await read()
        await self._enforce_landing(tab, after_read=True)
        return result

    async def _capture(self, tab: Tab, hide_secrets: bool) -> _Capture:
        """The page as the model reads it, under the URL rules (:meth:`_read_held`)."""
        config: BrowserConfig = self._config

        async def read() -> tuple[Viewport, PageLines]:
            # The window's size is read alongside the snapshot, not before it (item 342): in the Chrome of the user it
            # is one more round trip to the page on every capture, and the two reads do not depend on each other. When
            # one fails the other is cancelled (item 752): a snapshot left running after the call failed replaced the
            # tab's refs under the next call.
            sizing: asyncio.Task[Viewport] = asyncio.ensure_future(self._viewport(tab))
            snapping: asyncio.Task[PageLines] = asyncio.ensure_future(
                capture_page(
                    tab.page,
                    _ms(config.action_timeout_s),
                    hide_secrets,
                    tab.vault_held,
                    tab.filled_values,
                    tab.frame_navs,
                )
            )
            try:
                # The first to fail ends the wait, whichever it is; the other is cancelled below.
                await asyncio.wait((sizing, snapping), return_when=asyncio.FIRST_EXCEPTION)
                for task in (sizing, snapping):
                    failed: BaseException | None = task.exception() if task.done() else None
                    if failed is not None:
                        raise failed
                return sizing.result(), snapping.result()
            finally:
                for task in (sizing, snapping):
                    if not task.done():
                        task.cancel()
                    elif not task.cancelled():
                        task.exception()  # read, so that the one not raised here is not reported as never read

        # The page's watch of its own changes starts with the view a run acts from (item 1744), beside the read and
        # with nothing of it kept: a step after the view then knows whether the page was changing by itself.
        watching: asyncio.Task[Pulse] = asyncio.ensure_future(page_pulse(tab.page))
        try:
            viewport, (lines, part_note, unread) = await self._read_held(tab, read)
        finally:
            if not watching.done():
                watching.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watching
        _looked(tab)
        kept: tuple[SnapshotLine, ...] = viewport_filter(
            lines, viewport.width, viewport.height, config.viewport_margin_px
        )
        overlay, overlays = overlay_lines(lines, viewport.width, viewport.height)
        return _Capture(
            lines=lines,
            rendered=render_lines(kept),
            refs=count_refs(kept),
            offscreen=max(0, count_refs(lines) - count_refs(kept)),
            overlay=render_lines(overlay),
            overlays=overlays,
            partial=part_note,
            unread=unread,
        )

    async def _capture_loaded(self, tab: Tab, hide_secrets: bool) -> _Capture:
        """Capture after a navigation; a nearly empty first view gets one more, longer, settle before it is shown."""
        capture: _Capture = await self._capture(tab, hide_secrets)
        if capture.refs >= _MIN_REFS_AFTER_LOAD or tab.page.url in _BLANK_URLS:
            return capture
        await wait_dom_quiet(tab.page, _LATE_QUIET_MS, _LATE_MAX_MS, _ms(self._config.navigation_timeout_s))
        return await self._capture(tab, hide_secrets)

    async def _tab_title(self, tab: Tab) -> str:
        """The title of ``tab``'s page; a page on a URL the rules forbid is not read (item 554), its title included: a
        tab in the background a popup's redirect or a page's own timer sent there is reset when it is switched to."""
        if not self._may_show(tab.page.url):
            return _UNREAD_TITLE
        try:
            return await page_title(tab.page)
        except BrowserError as error:
            _log.warning("browser_tab_title_unavailable", error=error.message)
            return "(title unavailable)"

    def _may_show(self, url: str) -> bool:
        """Whether a page at ``url`` may be read: one the URL rules allow, a blank one, or Chrome's own error page."""
        if url.startswith(_ERROR_PAGE) or url in _BLANK_URLS:
            return True
        config: BrowserConfig = self._config
        return check_browser_url(url, config.allowed_hosts, config.blocked_hosts, self._server).allowed

    async def _summaries(self, thread: ThreadTabs) -> tuple[TabSummary, ...]:
        tabs: list[Tab] = list(thread.tabs)
        titles: list[str] = list(await asyncio.gather(*(self._tab_title(tab) for tab in tabs)))
        return tuple(
            TabSummary(index=index, url=tab.page.url, title=title, active=index - 1 == thread.active)
            for index, (tab, title) in enumerate(zip(tabs, titles, strict=True), start=1)
        )

    async def _assemble(
        self, thread: ThreadTabs, tab: Tab, capture: _Capture, body: str, mode: Literal["full", "delta"]
    ) -> PageView:
        url: str = tab.page.url
        title: str = await self._tab_title(tab)
        await self._let_files_land(thread)
        if not capture.rendered and url not in _BLANK_URLS and await shown_pdfs(tab.page):
            add_note(tab, _SHOWS_A_PDF)
        view: PageView = PageView(
            tab_index=thread.active + 1,
            url=url,
            title=title,
            status=tab.status,
            challenge=tab.challenged or challenge_title(title),
            mode=mode,
            body=body,
            overlay=capture.overlay,
            overlays=capture.overlays,
            offscreen_refs=capture.offscreen,
            tabs=await self._summaries(thread),
            notes=(
                *tab.notes,
                *((capture.partial,) if capture.partial else ()),
                *_unread_notes(mode, capture.unread, tab.rendered_unread),
                *((_TAB_AWAITED,) if tab.unreported else ()),
            ),
        )
        if not view.challenge:
            self._read_unchallenged(thread, url)
        tab.notes.clear()
        tab.lines = capture.lines
        tab.rendered = capture.rendered
        tab.rendered_url = url
        tab.rendered_partial = bool(capture.partial)
        tab.rendered_unread = capture.unread
        return view

    async def _let_files_land(self, thread: ThreadTabs) -> None:
        """Wait for the files that began to come in for the chat a moment ago, each :data:`_FILE_WAIT_S` at most from
        when it began."""
        for ended, began in [file for tab in thread.tabs for file in tab.downloading.items()]:
            with suppress(TimeoutError):
                async with asyncio.timeout(began + _FILE_WAIT_S - time.monotonic()):
                    await ended.wait()

    async def _full_view(self, thread: ThreadTabs, tab: Tab, hide_secrets: bool) -> PageView:
        await self._settle(tab)
        return await self._settled_view(thread, tab, hide_secrets)

    async def _settled_view(self, thread: ThreadTabs, tab: Tab, hide_secrets: bool) -> PageView:
        """The whole page, of a tab that has just settled."""
        capture: _Capture = await self._capture(tab, hide_secrets)
        return await self._assemble(thread, tab, capture, capture.rendered, "full")

    async def _changes_view(self, thread: ThreadTabs, tab: Tab, hide_secrets: bool) -> PageView:
        """The page as it is now, as a delta against the last view when that is clearly smaller."""
        capture: _Capture = await self._capture(tab, hide_secrets)
        if tab.rendered and tab.rendered_url == tab.page.url:
            diff = diff_views(tab.rendered, capture.rendered)
            # A part of the page is not compared with a whole one, either way: what it leaves out would read as gone,
            # or as new.
            if prefer_diff(diff, capture.rendered) and not capture.partial and not tab.rendered_partial:
                return await self._assemble(thread, tab, capture, render_diff(diff), "delta")
        return await self._assemble(thread, tab, capture, capture.rendered, "full")

    def _require_allowed(self, url: str) -> None:
        """The rules on an address before the browser is sent to it, as the model wrote it: a refusal this early costs
        no request. Chrome reads the address again on the way (:meth:`_on_request`), in its own spelling."""
        verdict = check_browser_url(url, self._config.allowed_hosts, self._config.blocked_hosts, self._server)
        if not verdict.allowed:
            raise ForbiddenUrlError(_FORBIDDEN_MESSAGE, url, verdict.reason, "document")

    # ------------------------------------------------------------------ the rules on what Chrome sends

    def _judge(
        self,
        url: str,
        navigation: bool,
        resource_type: str,
        page: Page | None,
        sender: str | None,
        tab: Page | None = None,
    ) -> UrlVerdict:
        """The rules on one request Chrome is about to send; ``page`` the page whose main frame it navigates, when it
        is one, so that the error page it then shows can be told from a page that failed to load, ``sender`` the
        address of the document that sent it, when it can be named (:func:`sending_document`), and ``tab`` the page
        that document is in (:func:`sending_tab`). A rule that fails on an address refuses it: the request must be
        answered either way, or Chrome holds it for good.

        What no request may carry in its address (:meth:`_kept_out_of`) is looked for in the requests a page sends, and
        only in those of the documents of the origin it was typed into, in the tab it was typed into: a rule that acts
        differently by what a secret is tells whoever can watch it act, and in every other tab the one who can is the
        run, whose own script (``browser_eval``) tries addresses and reads which were refused (a list of 1,640 words
        gave a weak password up in twelve requests). In the tab the value was typed into the guard ends as Dot opens an
        address there (:meth:`_leave_login`), before a script of the run or a page it opens is in it. A navigation of a
        tab's main frame is not a request a page sends but the run's own, however it came about (the run opened the
        address, clicked the link, typed into the form the page then sends): it is judged by the rules on addresses and
        by no value filled, since a run cannot carry a value it never saw, and a refusal by a value would tell it
        whether a guess is the value."""
        kept: tuple[str, ...] = () if page is not None else self._kept_out_of(sender, tab)
        if kept and in_address(url, kept):
            verdict: UrlVerdict = UrlVerdict(allowed=False, reason=_CARRIES_SECRET)
        else:
            try:
                verdict = request_verdict(
                    url,
                    navigation,
                    self._config.allowed_hosts,
                    self._config.blocked_hosts,
                    self._server,
                )
            except Exception:  # noqa: BLE001 - logged with its traceback, and the request is refused
                _log.exception("browser_request_unjudged", url=truncate_middle(url, _LAUNCH_ERROR_CHARS))
                verdict = UrlVerdict(allowed=False, reason="the URL rules could not read this address")
        if not verdict.allowed:
            if page is not None:
                # What the run reads of it: made from the values of its own chat (:meth:`_shown_to`).
                self._refusals[page] = _Refusal(url=self._shown_to(page, url), reason=verdict.reason)
            # Chrome probes ``chrome-extension://invalid/`` on its own, for every page: 24,600 of the 43,000 lines of
            # two days (57%), and the log's seven days gone in two. Every other refusal stays a line.
            (_log.debug if url == _CHROME_PROBE else _log.info)(
                "browser_request_refused",
                url=truncate_middle(self._shown(url), _LAUNCH_ERROR_CHARS),
                resource_type=resource_type,
                reason=verdict.reason,
            )
        return verdict

    def _kept_out_of(self, document: str | None, tab: Page | None) -> tuple[str, ...]:
        """The passwords and one-time codes that no request of the document at ``document``, in the page ``tab``, may
        carry in its address now (items 493 and 621): those typed into a document of its origin in that very tab. None
        for a document or a tab that cannot be named (:func:`sending_document`, :func:`sending_tab`), for a tab no value
        was typed into, and for a document of any other origin."""
        if document is None or tab is None:
            return ()
        now: float = time.monotonic()
        return tuple(
            held.value for held, until in self._kept_out.get(tab, {}).items() if until > now and held.covers(document)
        )

    def _shown(self, url: str) -> str:
        """``url`` as Dot writes it in its log (item 493): :meth:`_named` with every password and code kept out of
        addresses now, of whatever site and tab, and without the cookies any chat's scripts ran with (item 533). That
        is the words of a log line, which no page and no run reads; no request is judged by them."""
        now: float = time.monotonic()
        live: tuple[str, ...] = tuple(value for value, until in self._vault_secrets.items() if until > now)
        return self._words_of(url, live, tuple(value for values in self._cookie_values.values() for value in values))

    def _shown_to(self, page: Page, url: str) -> str:
        """``url`` as the chat that owns ``page`` reads it in a refusal or a note (item 621): :meth:`_named` with the
        passwords and codes that chat filled and the cookies its scripts ran with, and no other chat's. Whatever sent
        the page to the address chose it, a run among them, and the words change when it carries a value: made from
        every chat's values, they would tell a run in a chat that filled nothing whether a word of its own is the
        password another chat filled (a list of words in the address tells whether one is, and halving finds it)."""
        thread_id: str | None = next(
            (one for one, thread in self._threads.items() if any(tab.page is page for tab in thread.tabs)),
            None,
        )
        now: float = time.monotonic()
        mine: tuple[str, ...] = () if thread_id is None else tuple(self._vault_values.get(thread_id, ()))
        live: tuple[str, ...] = tuple(value for value in mine if self._vault_secrets.get(value, 0.0) > now)
        cookies: tuple[str, ...] = () if thread_id is None else tuple(self._cookie_values.get(thread_id, ()))
        return self._words_of(url, live, cookies)

    def _words_of(self, url: str, live: tuple[str, ...], cookies: tuple[str, ...]) -> str:
        """``url`` as :meth:`_named` names it when it carries one of ``live``, else with the forms of them that masking
        knows masked; and with ``cookies`` taken out: a script may have put one in the address it sends the tab to."""
        if live and in_address(url, live):
            return masked(self._named(url, live), cookies, HIDDEN_VALUE)
        return masked_each(url, ((live, MASK), (cookies, HIDDEN_VALUE)))

    @staticmethod
    def _named(url: str, live: tuple[str, ...]) -> str:
        """``url``, which carries one of ``live`` however its escapes write it (:func:`in_address`), named for a
        refusal or a log line: by its host alone, or by its scheme when the value is in the host, since a form of the
        value masking does not know may be anywhere in it. Naming never fails: the request it is for is answered either
        way."""
        try:
            parts = urlsplit(url)
        except ValueError as error:
            # An address of a host Python cannot split (unbalanced brackets) is named alone, and why is logged.
            _log.info("browser_address_unnamed", error=type(error).__name__)
            return "[an address that carries a filled value]"
        host: str = parts.hostname or ""
        if in_address(host, live):
            return f"{parts.scheme}://[a host that carries a filled value]"
        return f"{parts.scheme}://{host}/[an address that carries a filled value]"

    async def _on_request(self, route: Route, request: Request) -> None:
        """The route of Dot's own Chrome: a request the rules refuse fails in the page as blocked by the client; the
        rest go on. A page that closed under its request has nothing left to answer."""
        sender: Page | None = sending_tab(request)
        verdict: UrlVerdict = self._judge(
            request.url,
            request.is_navigation_request(),
            request.resource_type,
            main_page_of(request),
            None if sender in self._kept_out and steered(request) else sending_document(request),
            sender,
        )
        allowed: bool = verdict.allowed
        if allowed and sender is not None:
            why: str | None = await self._not_public(sender, request.url)
            if why is not None:
                allowed = False
                self._refuse_non_public(sender, main_page_of(request), request.url, request.resource_type, why)
        try:
            if not allowed:
                await route.abort(_ABORT_REASON)
            elif await self._form_frames.before(request):
                kept = {name: value for name, value in request.headers.items() if name.lower() not in _FORM_HEADERS}
                await route.continue_(method="GET", post_data="", headers=kept)
            else:
                await route.continue_()
        except PlaywrightError as error:
            _log.info(
                "browser_request_unanswered",
                url=truncate_middle(self._shown(request.url), _LAUNCH_ERROR_CHARS),
                error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
            )

    async def _guard_hops(self, page: Page) -> None:
        """Ask Chrome about every request of ``page`` through a Fetch session of the tab's own, redirect hops included:
        the route of the context is asked about the first address of a navigation only (measured 2026-10-15: of
        localhost → 302 → Dot's port, the route saw localhost and Chrome fetched Dot's port). A frame of another site,
        which Chrome runs as a target of its own, is not reached from here; the route sees its first requests, and one
        that sent a form is listened to by itself (:class:`FormFrames`).

        The session is set up once per page, and every call returns only once Chrome has it: a navigation that starts
        before then is not asked about at all (measured 2026-10-16: the guard begun when Chrome announced a new tab was
        still under way when the tab's first navigation started, and a redirect hop of one such navigation in five
        reached Dot's port)."""
        guarding: asyncio.Task[None] | None = self._guarded.get(page)
        if guarding is None:
            guarding = asyncio.create_task(self._set_up_guard(page))
            self._guarded[page] = guarding
            page.on("close", self._forget_page)
        await asyncio.shield(guarding)

    async def _set_up_guard(self, page: Page) -> None:
        """The Fetch session of :meth:`_guard_hops`. One that could not be set up is forgotten, so that the next call
        tries again. Closing the browser does not cancel it: it fails as the browser goes, and its callers get that
        failure rather than a cancellation of their own."""
        try:
            cdp: CDPSession = await page.context.new_cdp_session(page)
            main: str | None = main_frame_id(await cdp.send("Page.getFrameTree"))
            self._hear(cdp, page, main)
            await cdp.send("Page.enable")
            await cdp.send("Fetch.enable", {"patterns": _FETCH_PATTERNS})
        except PlaywrightError:
            self._guarded.pop(page, None)
            raise

    def _hear(self, cdp: CDPSession, page: Page, main: str | None) -> None:
        """Judge what ``cdp`` will tell of the requests of ``page``, whose main frame is ``main``."""
        cdp.on("Fetch.requestPaused", partial(self._on_paused, cdp, page, main))
        cdp.on("Page.frameStartedNavigating", partial(self._on_navigating, page))

    async def _listen_to_frame(self, cdp: CDPSession, page: Page) -> None:
        """Judge the documents that a frame of ``page`` asks for, which Chrome runs as a target of its own
        (:class:`FormFrames`)."""
        self._hear(cdp, page, "")
        # Chrome tells of navigations from the moment it is asked, but says so only once the frame's own request went
        # through, which waits for this.
        asking: asyncio.Task[None] = asyncio.create_task(_ask_for_navigations(cdp))
        self._answering.add(asking)
        asking.add_done_callback(self._answering.discard)
        await cdp.send("Fetch.enable", {"patterns": _FETCH_DOCUMENTS})

    async def _guard_quietly(self, page: Page) -> None:
        """:meth:`_guard_hops` for a page that nothing waits for: one that closed meanwhile needs no guard, and one
        that could not be guarded is logged (the route still judges its first requests)."""
        try:
            await self._guard_hops(page)
        except PlaywrightError as error:
            if page.is_closed():
                return
            _log.warning(
                "browser_page_unguarded",
                url=truncate_middle(page.url, _LAUNCH_ERROR_CHARS),
                error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
            )

    def _forget_page(self, page: Page) -> None:
        self._guarded.pop(page, None)
        self._asked_again.pop(page, None)
        self._refusals.pop(page, None)
        self._public_only_pages.discard(page)

    async def _not_public(self, page: Page | None, url: str) -> str | None:
        """Why a request of ``page`` to ``url`` is refused before it is sent, when the page is one a web tool holds to
        the public internet (item 1319): the address it names or resolves to is not a public one, or cannot be read (a
        refusal where the answer is unknown). ``None`` for any other page, so that a page of the browser tools reaches
        what it reached, and for an address that is public. A host's addresses are looked at once in
        ``_PUBLIC_HOST_TTL_S``; the connection Chrome made is read again after the page (:meth:`_require_public`)."""
        if page is None or page not in self._public_only_pages:
            return None
        try:
            parts = urlsplit(url)
            host: str | None = parts.hostname
        except ValueError:
            return "its address could not be read"
        if parts.scheme.lower() not in _NETWORK_SCHEMES:
            return None
        key: str = (host or "").lower()
        now: float = time.monotonic()
        known: tuple[float, str | None] | None = self._public_hosts.get(key)
        if known is not None and known[0] > now:
            return known[1]
        why: str | None = await unread_or_non_public(host or "", _PUBLIC_LOOK_TIMEOUT_S)
        self._public_hosts[key] = (now + _PUBLIC_HOST_TTL_S, why)
        return why

    def _on_navigating(self, page: Page, event: Mapping[str, object]) -> None:
        """Keep a navigation of ``page`` that starts, and whether it asks for a page it showed before (item 4111)."""
        navigation: str = str(event.get("loaderId"))
        again: bool = event.get("navigationType") in _ASKED_AGAIN
        if again:
            self._asked_again.setdefault(page, set()).add(navigation)
        self._form_frames.started(page, navigation, str(event.get("url")), again)

    def _on_paused(self, cdp: CDPSession, page: Page, main: str | None, event: Mapping[str, object]) -> None:
        task: asyncio.Task[None] = asyncio.create_task(self._answer_paused(cdp, page, main, event))
        self._answering.add(task)
        task.add_done_callback(self._answering.discard)

    async def _answer_paused(self, cdp: CDPSession, page: Page, main: str | None, event: Mapping[str, object]) -> None:
        paused: _Paused | None = paused_request(event)
        if paused is None:
            # A request that cannot be read is refused rather than held, when it can be answered at all.
            _log.warning("browser_hop_unreadable", fields=sorted(event))
            request_id: object = event.get("requestId")
            if isinstance(request_id, str):
                await self._answer_hop(cdp, page, request_id, "", False, {})
            return
        # The main frame's navigation is the page's; when its id is not known, any navigation is taken for it. A
        # request of the main frame is sent by the document the frame shows; for a request of another frame no document
        # is named here (the route names it, for the first request of each).
        in_main: bool = (main is None and paused.navigation) or main == paused.frame_id
        navigated: Page | None = page if paused.navigation and in_main else None
        sender: str | None = document_of(page.main_frame) if in_main else None
        verdict: UrlVerdict = self._judge(paused.url, paused.navigation, paused.resource_type, navigated, sender, page)
        allowed: bool = verdict.allowed
        if allowed:
            why: str | None = await self._not_public(page, paused.url)
            if why is not None:
                allowed = False
                self._refuse_non_public(page, navigated, paused.url, paused.resource_type, why)
        # A form is sent when somebody sends it, and never again by Back, Forward or Reload, whoever goes there (the
        # run, the owner from the phone, the page itself): Dot's Chrome keeps no cache to bring its answer back from,
        # and asks nobody whether the form may go twice. The page is asked for by its address instead (item 4111).
        asked: set[str] = self._asked_again.get(page, set())
        again: bool = paused.method == "POST" and paused.loader_id in asked
        asked.discard(paused.loader_id)
        changed: dict[str, object] = paused.by_address() if again else {}
        await self._answer_hop(cdp, page, paused.request_id, paused.url, allowed, changed)

    def _refuse_non_public(self, page: Page, navigated: Page | None, url: str, resource_type: str, why: str) -> None:
        """Keep and log the refusal of a request to a non-public address (item 1319): a navigation is kept for the error
        of the call (:meth:`_refused_navigation`), as the refusals of the URL rules are."""
        if navigated is not None:
            self._refusals[page] = _Refusal(url=self._shown_to(page, url), reason=why, message=_NOT_PUBLIC_MESSAGE)
        _log.info(
            "browser_request_refused",
            url=truncate_middle(self._shown(url), _LAUNCH_ERROR_CHARS),
            resource_type=resource_type,
            reason=f"{why}; {_NOT_PUBLIC_MESSAGE}",
        )

    async def _answer_hop(
        self, cdp: CDPSession, page: Page, request_id: str, url: str, allowed: bool, changed: Mapping[str, object]
    ) -> None:
        """Let the request ``request_id`` go on, with what is ``changed`` of it, or fail it as blocked by the client. A
        page that closed under its request, or that cancelled or finished the request before this answer came
        (:data:`_REQUEST_GONE`), has nothing left to answer: the first is not logged and the second only at debug level,
        as it happens with the ordinary traffic of a page. Any other failure to answer is a warning."""
        try:
            if allowed:
                await cdp.send("Fetch.continueRequest", {"requestId": request_id, **changed})
            else:
                await cdp.send("Fetch.failRequest", {"requestId": request_id, "errorReason": _FAIL_REASON})
        except PlaywrightError as error:
            if page.is_closed():
                return
            if _REQUEST_GONE in str(error):
                _log.debug(
                    "browser_hop_gone", url=truncate_middle(self._shown(url), _LAUNCH_ERROR_CHARS), allowed=allowed
                )
                return
            _log.warning(
                "browser_hop_unanswered",
                url=truncate_middle(self._shown(url), _LAUNCH_ERROR_CHARS),
                error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
            )

    def _refused_navigation(self, error: BrowserError, page: Page) -> ForbiddenUrlError | None:
        """The refusal behind a failed navigation of ``page``, ``None`` when it failed for another reason: Chrome says
        a request was blocked, and the navigation the rules refused on that page says which and why. Without such a
        refusal the block is another's (an extension of the profile blocks the same way, item 264) and the failure
        is reported as it is."""
        if not blocked_by_rules(error):
            return None
        refusal: _Refusal | None = self._refusals.pop(page, None)
        if refusal is None:
            return None
        return ForbiddenUrlError(refusal.message or _FORBIDDEN_MESSAGE, refusal.url, refusal.reason, "document")

    async def _navigate_checked(self, page: Page, url: str, attempts: int) -> Navigation:
        """:func:`navigate`, with a navigation the rules refused on the way reported as such."""
        config: BrowserConfig = self._config
        try:
            return await navigate(page, url, _ms(config.navigation_timeout_s), attempts, config.navigation_backoff_ms)
        except BrowserError as error:
            refused: ForbiddenUrlError | None = self._refused_navigation(error, page)
            if refused is None:
                raise
            raise refused from error

    async def _blank(self, page: Page) -> None:
        """Reset ``page`` to a blank page after a refusal. Chrome's error page for the refused request can commit after
        the refusal is reported and interrupt the reset, which is then tried again as any interrupted navigation is."""
        config: BrowserConfig = self._config
        await navigate(
            page,
            "about:blank",
            _ms(config.navigation_timeout_s),
            config.navigation_attempts,
            config.navigation_backoff_ms,
        )

    async def _enforce_landing(self, tab: Tab, *, after_read: bool = False) -> None:
        """A redirect, a click, a script or a page's own timer may have sent the tab to a URL the rules forbid; leave it
        before anything is read from it or done in it. Every operation that reads a run's tab or acts in it asks this
        first (item 554): a popup's first redirect is not held in Dot's own Chrome, and the Chrome of the user holds
        none of its requests. One the rules refused on the way shows Chrome's error page, which is left the same way. A
        frame of the page on such a URL is left for a blank page (:meth:`_leave_refused_frames`); with ``after_read``,
        the check that follows a read, a frame left fails the call, since the read may hold its page."""
        landed: str = tab.page.url
        config: BrowserConfig = self._config
        if landed.startswith(_ERROR_PAGE):
            refused: _Refusal | None = self._refusals.get(tab.page)
            if refused is None:
                if _LOAD_FAILED_NOTE not in tab.notes:
                    add_note(tab, _LOAD_FAILED_NOTE)
                return
            await self._blank_refused(tab.page)
            self._refusals.pop(tab.page, None)
            raise ForbiddenUrlError(
                "the page was sent to a URL that may not be opened; the request was refused and the tab was reset to "
                "a blank page",
                refused.url,
                refused.reason,
                "document",
            )
        verdict = check_browser_url(landed, config.allowed_hosts, config.blocked_hosts, self._server)
        if verdict.allowed:
            # The page is where it may be: a refusal on the way there, which it then left, is over.
            self._refusals.pop(tab.page, None)
            await self._leave_refused_frames(tab, after_read)
            return
        await self._blank_refused(tab.page)
        raise ForbiddenUrlError(
            "the page ended up on a URL that may not be opened; the tab was reset to a blank page",
            landed,
            verdict.reason,
            "document",
        )

    async def _leave_refused_frames(self, tab: Tab, after_read: bool) -> None:
        """Send each frame of the page that is on a URL the rules forbid to a blank page (item 554), so that nothing of
        it is read or done: a frame of another site, which Chrome runs as a target of its own, is not reached by the
        tab's guard (:meth:`_guard_hops`), so the hops of its redirects are not held, and the Chrome of the user holds
        no request of a frame at all. A frame that cannot be left takes the tab with it. After a read
        (``after_read``) a frame left fails the call: the read may hold what the frame showed."""
        config: BrowserConfig = self._config
        left: list[PlaywrightFrame] = []
        refusal: ForbiddenUrlError | None = None
        for frame in tab.page.frames:
            if frame is tab.page.main_frame or frame.is_detached() or _within(frame, left):
                continue
            url: str = frame.url
            if not _judged_in_frame(url):
                continue
            verdict: UrlVerdict = check_browser_url(url, config.allowed_hosts, config.blocked_hosts, self._server)
            if verdict.allowed:
                continue
            try:
                with self._owner_hold.unless_held():
                    await frame.goto("about:blank", wait_until="commit", timeout=_ms(config.navigation_timeout_s))
            except PlaywrightError as error:
                if frame.is_detached():
                    continue
                await self._blank_refused(tab.page)
                raise ForbiddenUrlError(
                    "a frame of the page is on a URL that may not be opened and could not be left; the tab was reset "
                    "to a blank page",
                    url,
                    verdict.reason,
                    "document",
                ) from error
            left.append(frame)
            _log.info("browser_frame_left", url=truncate_middle(self._shown(url), _SHOWN_URL_CHARS))
            add_note(
                tab,
                "a frame of the page was on a URL that may not be opened "
                f"({short_address(self._shown_to(tab.page, url), _SHOWN_URL_CHARS)}: {verdict.reason}); it was left "
                "for a blank page",
            )
            if refusal is None:
                refusal = ForbiddenUrlError(
                    "a frame of the page went to a URL that may not be opened while the page was read; it was left "
                    "for a blank page and nothing of this read is shown: read the page again",
                    url,
                    verdict.reason,
                    "document",
                )
        if after_read and refusal is not None:
            raise refusal

    async def _load(self, thread: ThreadTabs, tab: Tab, url: str, hide_secrets: bool) -> PageView:
        self._require_allowed(url)
        config: BrowserConfig = self._config
        tab.status = None
        tab.challenged = False
        try:
            navigation: Navigation = await self._navigate_checked(tab.page, url, config.navigation_attempts)
        except ForbiddenUrlError as refused:
            # The tab shows Chrome's error page for the refused request; it is left as a page the rules forbid is.
            await self._blank(tab.page)
            raise ForbiddenUrlError(
                f"{refused.message}; the tab was reset to a blank page",
                refused.url,
                refused.reason,
                refused.resource_type,
            ) from refused
        if navigation.status is not None:
            tab.status = navigation.status
        if navigation.redirected_to is not None:
            # Chrome cut the navigation off and the tab stands on the page that did it (item 1296): read, with a note.
            moved_to: str = short_address(self._shown_to(tab.page, navigation.redirected_to), _SHOWN_URL_CHARS)
            add_note(tab, f"the page redirected to {moved_to}")
        settled: bool = await self._settle_loaded(tab)
        await self._enforce_landing(tab)
        capture: _Capture = (
            await self._capture_loaded(tab, hide_secrets) if settled else await self._capture(tab, hide_secrets)
        )
        return await self._assemble(thread, tab, capture, capture.rendered, "full")

    async def _settle_loaded(self, tab: Tab) -> bool:
        """Settle the page a navigation has just loaded; whether it settled (item 954). A page that answers and does
        not settle in time (one still parsing, or busy past the quiet window) is shown as it is with a note that it is
        still loading, rather than failing the call: a run told only that the open failed read the very page with the
        next call (LinkedIn, X). A tab whose page answers nothing (:class:`TabSilentError`), from which nothing could
        be read either, still fails, saying to open the page in a new tab."""
        try:
            await self._settle(tab)
        except (ForbiddenUrlError, TabSilentError):
            raise
        except BrowserError as error:
            _log.info("browser_unsettled_after_load", error=str(error), url=truncate_middle(tab.page.url, 200))
            # The wait for the navigation to commit may have said it already (:meth:`_let_commit`).
            if _STILL_LOADING not in tab.notes:
                add_note(tab, _STILL_LOADING)
            return False
        return True

    # ------------------------------------------------------------------ public operations
    # A view the model reads takes ``hide_secrets``: the value of a field the page marks secret then shows as
    # ``[hidden]``, in the page's lines and in a screenshot (item 467); the tools give it in every mode but yolo.

    async def open_url(self, thread_id: str, url: str, hide_secrets: bool, *, public_only: bool = False) -> PageView:
        """Navigate the current tab of the thread. With ``public_only`` (a web tool rendering a page in the run's tab,
        :func:`dotagent.tools.web._renderer_for`) every request the tab sends meanwhile, redirect hops and the page's
        own resources included, is refused before it is sent when its address is not a public one or cannot be read
        (item 1319); in Dot's own Chrome only, where the requests are Dot's to answer. The browser tools never ask."""
        # The rules on the address first: a refused one leaves the chat's tabs as they were.
        self._require_allowed(url)
        async with self._acting(thread_id, opens=True) as thread:
            tab: Tab = await self._current_tab(thread)
            left: bool = await self._leave_login(tab)
            held: bool = public_only and self._config.mode == "own"
            if held:
                self._public_only_pages.add(tab.page)
            try:
                view: PageView = await self._load(thread, tab, url, hide_secrets)
            finally:
                if held:
                    self._public_only_pages.discard(tab.page)
            if not left:
                return view
            with contextlib.suppress(BrowserError):
                await forget_history(tab.page)  # the blank page in between: nothing to go back to
            filed: bool = tab.page.url in _BLANK_URLS and url not in _BLANK_URLS
            return view.model_copy(update={"notes": (*view.notes, _LEFT_FOR_FILE_NOTE)}) if filed else view

    async def _leave_login(self, tab: Tab) -> bool:
        """Have ``tab`` leave the pages that may hold a login typed into it, for Dot to open an address there (item
        4459), in the same tab, as some sites sign out one that closed. Nothing of theirs goes along: they end on a
        blank page, the tab forgets the way back to them, the window has no name they gave it, and what Dot does by the
        value in the addresses of requests ends. What the tab keeps for a site has to stay, as the session may hang on
        it: Dot looks there for a copy (:func:`stored_for`), and scripts stay off a site where it finds one or cannot
        tell (:attr:`Tab.kept_in`). Whether there was a login to leave."""
        kept_in: list[SameOrigin] = list(tab.kept_in)
        if not tab.holds_login and not kept_in:
            return False
        page: Page = tab.page
        await self._blank(page)
        for origin in kept_in:
            entries: JsonValue = await stored_for(page, origin)
            if entries is not None and not _has_copy(entries, _given(tab, origin.address)):
                tab.kept_in.discard(origin)
        if kept_in:
            await self._blank(page)
        await unname_window(page, tab.window_name)
        await forget_history(page)
        tab.holds_login = False
        self._kept_out.pop(page, None)
        return True

    async def new_tab(self, thread_id: str, url: str, hide_secrets: bool) -> PageView:
        """Open ``url`` in a new tab that becomes the current one."""
        self._require_allowed(url)
        async with self._acting(thread_id, opens=True) as thread:
            before: Tab | None = thread.tabs[thread.active] if thread.tabs else None
            tab: Tab = await self._create_tab(thread)
            view: PageView = await self._load(thread, tab, url, hide_secrets)
            if before is None or before not in thread.tabs or tab.page.url not in _BLANK_URLS:
                return view
            # The address was a file, which left the new tab blank: the chat goes on in the tab it had and is told there
            # what becomes of the file, which goes on coming in without its tab (item 4455).
            tab.notes = before.notes
            thread.active = thread.tabs.index(before)
            await self._close_tab_object(thread, tab)
            back: PageView = await self._full_view(thread, before, hide_secrets)
            return back.model_copy(update={"notes": (*view.notes, *back.notes)})

    async def snapshot(self, thread_id: str, hide_secrets: bool) -> PageView:
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            return await self._full_view(thread, tab, hide_secrets)

    async def find(self, thread_id: str, needle: str, limit: int, hide_secrets: bool) -> FindResult:
        """Search the whole page, also outside the viewport, for elements whose role or name contains ``needle``; a
        hidden value is not searched."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            capture: _Capture = await self._capture(tab, hide_secrets)
            tab.lines = capture.lines
            matches: tuple[str, ...] = find_lines(capture.lines, needle, len(capture.lines))
            return first_matches(tab.page.url, matches, limit, False)

    async def links(self, thread_id: str, needle: str, limit: int, hide_secrets: bool) -> FindResult:
        """The links of the whole page with absolute targets; ``needle`` filters on link text and target."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            capture: _Capture = await self._capture(tab, hide_secrets)
            tab.lines = capture.lines
            matches: tuple[str, ...] = link_lines(capture.lines, tab.page.url, needle, len(capture.lines))
            return first_matches(tab.page.url, matches, limit, False)

    async def background_calls(self, thread_id: str, needle: str, limit: int, hide_secrets: bool) -> FindResult:
        """The calls the page of the thread's current tab made in the background (XHR and fetch, item 714) whose address
        contains ``needle``, newest first, with what :meth:`held_back` holds back taken out."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)

            async def read() -> list[str]:
                held: Held = self._held(thread_id)

                def shown_as(url: str) -> str:
                    return self.held_back(thread_id, hidden_address(url) if hide_secrets else url, held=held)

                return call_lines(list(tab.calls), needle, len(tab.calls), shown_as)

            # Under the URL rules, as every read of a tab is (item 554).
            lines: list[str] = await self._read_held(tab, read)
            # The calls are numbered from 0 as they come, so a higher first number says older ones are gone.
            dropped: bool = bool(tab.calls) and tab.calls[0].number > 0
            return first_matches(self.held_back(thread_id, tab.page.url), lines, limit, dropped)

    async def console_messages(self, thread_id: str, level: str | None, limit: int, hide_secrets: bool) -> FindResult:
        """What the page of the thread's current tab wrote to its console since it was loaded, and the errors its
        scripts did not catch (item 746), newest first, ``level`` only when given, with what :meth:`held_back` holds
        back taken out."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)

            async def read() -> list[str]:
                held: Held = self._held(thread_id)

                def shown_as(url: str) -> str:
                    return short_address(self.held_back(thread_id, url, held=held), _SHOWN_URL_CHARS)

                return console_lines(list(tab.console), level, len(tab.console), shown_as, hide_secrets)

            # Under the URL rules, as every read of a tab is (item 554).
            lines: list[str] = await self._read_held(tab, read)
            held = self._held(thread_id)
            return first_matches(
                self.held_back(thread_id, tab.page.url, held=held),
                [self.held_back(thread_id, line, held=held) for line in lines],
                limit,
                len(tab.console) == tab.console.maxlen,
            )

    async def set_viewport(self, thread_id: str, width: int | None, height: int | None) -> Viewport:
        """Give the thread's current tab the page area ``width`` by ``height`` CSS pixels (item 746), or, with no
        ``width``, the size every tab of Dot's Chrome has (the one of Settings › Access › Browser, or its window's); it
        returns
        the size the page then measures. Dot's own Chrome only: the open Chrome of the user is never given an emulation
        of Playwright's, and its window is theirs."""
        if self._config.mode == "attach":
            raise BrowserError(
                "the browser is the open Chrome of the owner, whose window is theirs: Dot does not resize it or put an "
                "emulation on it. Look at the page at a phone's size with Dot's own Chrome "
                "(Settings › Access › Browser)",
                {"mode": self._config.mode},
            )
        async with self._acting(thread_id, opens=False) as thread:
            tab: Tab = await self._current_tab(thread)
            if width is None and tab.viewport is None:
                return await self._viewport(tab)
            size: Viewport = Viewport(width=width or 0, height=height or _PHONE_HEIGHT)
            try:
                # The size is laid over the tab's own with a DevTools session of the tab's. Where every tab follows its
                # window (item 354), ending the session's size gives the tab that back rather than a fixed copy of the
                # size it had. Where every tab has the size of Settings › Access › Browser, the session gives it that
                # size:
                # ending its override ends Playwright's too, which Playwright, seeing no change of its own, does not
                # give again.
                if width is None and tab.sizing is not None and self._config.fit_window:
                    await tab.sizing.send("Emulation.clearDeviceMetricsOverride")
                    await tab.sizing.detach()
                    tab.sizing = None
                elif width is not None or tab.sizing is not None:
                    if tab.sizing is None:
                        tab.sizing = await tab.page.context.new_cdp_session(tab.page)
                    given: Viewport = (
                        size
                        if width is not None
                        else Viewport(width=self._config.viewport_width, height=self._config.viewport_height)
                    )
                    await tab.sizing.send(
                        "Emulation.setDeviceMetricsOverride",
                        {"width": given.width, "height": given.height, "deviceScaleFactor": 0, "mobile": False},
                    )
            except PlaywrightError as error:
                raise BrowserError(
                    "setting the size of the tab failed",
                    {
                        "width": width,
                        "height": size.height,
                        "error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
                    },
                ) from error
            tab.viewport = None if width is None else size
            await self._settle(tab)
            return await self._read_held(tab, lambda: measure_viewport(tab.page))

    async def call_answer(self, thread_id: str, number: int, hide_secrets: bool) -> TextView:
        """What the server answered to the call ``number`` of :meth:`background_calls` (item 714), JSON written
        compactly with its secret keys hidden when ``hide_secrets``, and what :meth:`held_back` holds back taken out."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            call: Fetched | None = next((kept for kept in tab.calls if kept.number == number), None)
            if call is None:
                raise BrowserError(
                    "no call kept in this tab has that number (the tab keeps its newest 50): list them again with "
                    "browser_requests",
                    {"number": number, "calls": len(tab.calls)},
                )
            answer: str = await self._read_held(tab, lambda: answer_text(call, hide_secrets))
            held: Held = self._held(thread_id)
            text: str = self.held_back(thread_id, answer, held=held)
            address: str = hidden_address(call.url) if hide_secrets else call.url
            return TextView(
                url=self.held_back(thread_id, address, held=held), text=text, offset=0, total_chars=len(text)
            )

    async def extract(
        self, thread_id: str, records: str, fields: dict[str, str], limit: int, hide_secrets: bool
    ) -> TextView:
        """The records the page of the thread's current tab holds by ``fields`` (item 714,
        :func:`~dotagent.browser.extract.extract_records`), written one JSON line each, with what :meth:`held_back`
        holds back taken out."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            found: ExtractedRecords = await self._read_held(
                tab, lambda: extract_records(tab.page, records, fields, limit, hide_secrets)
            )
            held: Held = self._held(thread_id)
            url: str = self.held_back(thread_id, tab.page.url, held=held)
            text: str = self.held_back(thread_id, render_records(url, found), held=held)
            return TextView(url=url, text=text, offset=0, total_chars=len(text))

    @property
    def quiet_reads(self) -> bool:
        """Whether a page may be read in a tab the user does not work in: a scratch tab of Dot's own Chrome, or in the
        user's Chrome a tab in a window of its own behind the user's (items 98 and 340), closed after the read. True in
        both modes."""
        return True

    @property
    def human_like(self) -> bool:
        """Whether a page read here passes the bot checks a plain request meets: Dot's own Chrome with a visible window.
        A headless Chrome is told apart (measured 2026-10-11: DuckDuckGo shows it a CAPTCHA and a visible Chrome its
        results), so it does not count; the user's Chrome is not used for searches."""
        return self._config.mode == "own" and not self._config.headless

    async def read_page(self, url: str, *, public_only: bool) -> RenderedDocument:
        """Read ``url`` (:meth:`_read_page`) as a use of Chrome that the idle close waits for. ``public_only`` is the
        rule of the web tools (``[web] allow_private_hosts`` off): the page is given back only when it was served from
        public addresses (:meth:`_require_public`)."""
        with self._in_use():
            return await self._read_page(url, public_only, None)

    async def read_page_ready(self, url: str, ready: PageReady, *, public_only: bool) -> RenderedDocument:
        """Read ``url`` as :meth:`read_page` does, once what ``ready`` waits for is on the page or its wait ended."""
        with self._in_use():
            return await self._read_page(url, public_only, ready)

    async def _require_public(self, landed: str, documents: Sequence[Response]) -> None:
        """The rule of the web tools for a page the browser read for them, which the plain client holds by connecting
        to checked addresses only (item 554): each document of the way, redirects included, and the page it ended on
        were served from public addresses. What Chrome connected to is asked of each response, so a name that was
        pointed at the local network after it was looked at shows too; the host of the page that landed is looked at as
        the plain client looks at one. What was served from a private or local address is not given back: the request
        for it, which a redirect of the page may have sent, a plain request would not have."""
        private: str | None = None
        for response in documents:
            try:
                served = await response.server_addr()
            except PlaywrightError:
                continue
            if served is not None and is_private_text(served["ipAddress"]):
                private = served["ipAddress"]
                break
        if private is None:
            host: str = urlsplit(landed).hostname or ""
            private = await non_public_address(host) if host else None
        if private is not None:
            raise ForbiddenUrlError(
                _NOT_PUBLIC_MESSAGE,
                landed,
                f"it was served from {private}",
                "document",
            )

    async def _open_scratch_page(self) -> Page:
        """Open a background scratch tab in the active browser context, raising :class:`BrowserError` when opening it
        fails in Playwright."""
        context: BrowserContext = await self._ensure_context()
        try:
            return await self._scratch_page(context)
        except PlaywrightError as error:
            raise BrowserError(
                "opening a tab failed",
                {"error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)},
            ) from error

    async def _read_page(self, url: str, public_only: bool, ready: PageReady | None) -> RenderedDocument:
        """Read ``url`` in a tab of its own, one no thread owns and that closes when the read is over: the address the
        page ended on, the status of its last main response and its HTML after JavaScript ran and the page settled. A
        page that answered with a bot wall gets a few seconds to pass its own check first. For the web tools, when a
        plain request was turned away. In the user's Chrome the tab opens in a window of its own behind the user's
        (items 98 and 340), which costs about 30 ms more to make than a tab."""
        self._require_allowed(url)
        config: BrowserConfig = self._config
        page: Page = await self._open_scratch_page()
        statuses: list[int] = []
        documents: list[Response] = []
        page.on("response", lambda response: _note_main_status(page, response, statuses, documents))
        # A file is no page to read, and nobody would be told of it: it does not come in behind the read (item 4455).
        page.on("download", lambda download: cancel_held([download]))
        try:
            if config.mode == "own":
                if public_only:
                    self._public_only_pages.add(page)
                await self._guard_hops(page)
            navigation: Navigation = await self._navigate_checked(page, url, config.navigation_attempts)
            first: int | None = _first_read_status(navigation, url)
            await _settle_read_page(page, config, first, ready)
            landed: str = page.url
            _require_read_landing(landed, self._refusals.pop(page, None), config, self._server)
            if public_only:
                await self._require_public(landed, documents)
            html: str = await _read_page_html(page, url)
        finally:
            self._public_only_pages.discard(page)
            await self._discard(page)
        return _rendered_document(url, landed, html, first, statuses)

    async def render_image(self, html: str, width: int, height: int) -> bytes:
        """The PNG of ``html`` drawn in a quiet tab of ``width`` by ``height`` CSS pixels (``generate_image``'s drawn
        path), as a use of Chrome that the idle close waits for. The page is the run's own writing, so it is given no
        way out: every request it makes is refused (only what it holds inline, ``data:`` addresses, loads), and its
        scripts are the caller's to forbid (:func:`dotagent.tools.images.drawn_page` sets a policy that bars them)."""
        with self._in_use():
            return await self._render_image(html, width, height)

    async def _render_image(self, html: str, width: int, height: int) -> bytes:
        config: BrowserConfig = self._config
        context: BrowserContext = await self._ensure_context()
        try:
            page: Page = await self._scratch_page(context)
        except PlaywrightError as error:
            raise BrowserError(
                "opening a tab failed", {"error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)}
            ) from error
        try:
            await page.route("**/*", _refuse_request)
            await page.set_viewport_size({"width": width, "height": height})
            await page.set_content(html, wait_until="load", timeout=_ms(config.navigation_timeout_s))
            # Web fonts written into the page (data: addresses) are decoded before the picture is taken.
            await page.evaluate("document.fonts.ready.then(() => true)")
            return await page.screenshot(
                type="png", animations="disabled", caret="initial", scale="css", timeout=_ms(config.action_timeout_s)
            )
        except PlaywrightError as error:
            raise BrowserError(
                "drawing the picture failed",
                {"width": width, "height": height, "error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)},
            ) from error
        finally:
            await self._discard(page)

    async def _background_tab(self, context: BrowserContext) -> Page:
        """A new tab created in the background through CDP. Playwright's ``new_page`` opens in the foreground, which
        brings Chrome to the front of the Mac (measured 2026-10-12, item 118) and takes the user's tab in the user's
        Chrome; a tab made this way does neither, and it still takes screenshots. In the Chrome of the user it opens in
        a window of its own (item 340), which keeps Dot's tabs out of the user's windows: made in the background, it
        stays behind the window the user works in, also when Chrome is the app in front, and leaves the app in front as
        it was. Either way the page runs at full speed once ``keep_focused`` has it (measured 2026-10-17: a tab made in
        the background draws no frame and ticks its timers 8 times a second until then, 61 frames and 208 ticks after,
        as in a window of its own); the window costs about 30 ms more to make than a tab. ``new_page`` stays for a
        context without a browser at hand."""
        browser: Browser | None = context.browser
        if browser is None:
            return await context.new_page()
        # Each tab is told apart by an address of its own: tabs made at the same time (a crawl reads pages side by side)
        # would otherwise all be handed the first new page (measured 2026-10-12: five calls, one page). It goes back to
        # a plain blank page at once, the address the URL rules and the tab views know.
        # A page Playwright reports before its address committed is told by the id Chrome gave the tab (the review of
        # every module): matched by its address once, it was let pass and the call waited out its time.
        mark: str = f"{_TAB_MARK}{secrets.token_hex(_TAB_MARK_BYTES)}"
        target: dict[str, object] = {"url": mark, "background": True}
        if self._config.mode == "attach":
            target["newWindow"] = True
        cdp: CDPSession = await browser.new_browser_cdp_session()
        arrived: asyncio.Queue[Page] = asyncio.Queue()
        # What kind of pages Playwright reported while this tab was waited for, for the error of a tab not handed
        # over (item 1160): none says that Playwright reported nothing, some that it reported pages and none was
        # matched. Never their addresses.
        reported: list[ReportedPage] = []

        def heard(page: Page) -> None:
            reported.append(reported_kind(page.url))
            arrived.put_nowait(page)

        context.on("page", heard)
        made: str | None = None
        try:
            answer: dict[str, object] = await cdp.send("Target.createTarget", target)
            made = target_id_of(answer)
            try:
                async with asyncio.timeout(self._config.action_timeout_s):
                    page: Page = await self._page_of_target(arrived, mark, made)
            except TimeoutError as error:
                raise BrowserError(
                    "opening a tab failed",
                    {
                        "error": f"Chrome did not hand over the new tab within {self._config.action_timeout_s:g} s",
                        "chrome": await _what_chrome_made(cdp, made),
                        "reported": reported_meanwhile(reported),
                    },
                ) from error
            await page.goto("about:blank", wait_until="commit")
        except BaseException:
            # The tab Chrome made is not left behind with no thread to close it: not handed over in time, not made
            # blank, or the run stopped while it waited.
            if made is not None:
                with contextlib.suppress(Exception):
                    await cdp.send("Target.closeTarget", {"targetId": made})
            raise
        finally:
            context.remove_listener("page", heard)
            await cdp.detach()
        return page

    @staticmethod
    async def _page_of_target(arrived: asyncio.Queue[Page], mark: str, made: str | None) -> Page:
        """The page of the tab Chrome made as ``made``, among the pages reported since it was asked for: by its
        address ``mark`` once that committed, else by the id of its tab. Another call's new tab is passed over."""
        while True:
            page: Page = await arrived.get()
            if page.url == mark:
                return page
            if made is not None and not page.is_closed() and await page_target_id(page) == made:
                return page

    async def _new_tab(self, context: BrowserContext) -> Page:
        """A thread's new tab: in the background, unless the window may be raised (item 97), when it is the window's
        visible tab as before."""
        if self._config.raise_window:
            return await self._dressed(await context.new_page())
        return await self._dressed(await self._background_tab(context))

    async def _scratch_page(self, context: BrowserContext) -> Page:
        """The tab of a quiet read: the blank one Chrome started with while no chat has taken it, which would stand in
        the window until Chrome is closed (item 4446), else a new one in the background: the tab the user works in, and
        the application in front, keep the front. It is Dot's and no tab: a dialog of its page is answered (item
        3993)."""
        page: Page = self._take_initial_page() or await self._dressed(await self._background_tab(context))
        early: EarlyEvents | None = self._early.get(page)
        if early is not None:
            await early.answer()
        return page

    async def _dressed(self, page: Page) -> Page:
        """``page`` told the colour scheme Settings › Access › Browser chose (item 354): Dot's own Chrome tells each of
        its pages
        from its start, the Chrome of the user only the tabs Dot opens in it, one by one."""
        if self._config.mode == "attach" and self._config.appearance != "system":
            try:
                await page.emulate_media(color_scheme=color_scheme(self._config.appearance))
            except BaseException:
                # No thread holds the tab yet: it is closed rather than left open in Chrome.
                await self._discard(page)
                raise
        return page

    async def _discard(self, page: Page) -> None:
        """Close a tab Dot is done with: a chat's, or a quiet read's in the read's ``finally``, where a close that
        fails must not replace the page already read, or the error that ended the read, with "closing a tab failed"
        (item 1297). A failure is logged, and the tab is left to the reaper, whose next round closes it again
        (:meth:`_close_strays`). Only the failures a closing tab has are kept out of the way (Chrome's refusal to
        close in time, a target already gone); anything else is a bug and is raised."""
        try:
            await self._close_page(page)
        except (BrowserError, PlaywrightError) as error:
            self._strays.add(page)
            _log.warning(
                "browser_tab_not_closed",
                url=truncate_middle(self._shown(page.url), _SHOWN_URL_CHARS),
                error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS),
            )

    async def _close_strays(self) -> None:
        """Try again to close the tabs that could not be closed; a tab that closed meanwhile (Chrome quit, the page
        itself) is forgotten, one that still cannot be closed waits for the next round."""
        for page in list(self._strays):
            if page.is_closed():
                self._strays.discard(page)
                continue
            try:
                await self._close_page(page)
            except (BrowserError, PlaywrightError) as error:
                _log.warning("browser_stray_tab_not_closed", error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS))
                continue
            self._strays.discard(page)

    async def _close_page(self, page: Page) -> None:
        """Close ``page``: the one way a chat's tab, its popup and a quiet read's tab close. Chrome is asked by its own
        ``Target.closeTarget``, and asked again until Playwright sees the tab closed. It drops a request that comes
        while the tab's next page takes the place of the one before, a moment that lasts as long as the page is busy,
        and ``page.close()`` asks once and waits for ever: a page busy for 0.4 s as its next one came was closed by it
        in none of 15 tries, by one request of Dot's in none, and by a request each 0.25 s in every one, half a second
        after the first (item 4460, measured 2026-12-31; item 960 had met it on the error page of a failed navigation).
        A tab with no browser at hand, or one closed already, is closed by ``page.close()``."""
        self._refusals.pop(page, None)
        try:
            async with asyncio.timeout(self._config.action_timeout_s):
                browser: Browser | None = page.context.browser
                asks: bool = browser is not None and not page.is_closed()
                target: str | None = await page_target_id(page) if asks else None
                if browser is None or target is None:
                    await page.close()
                    return
                await self._ask_to_close(browser, page, target)
        except TimeoutError as error:
            raise BrowserError(
                "closing a tab failed",
                {"error": f"Chrome did not close the tab within {self._config.action_timeout_s:g} s"},
            ) from error
        except Exception as error:
            if not browser_gone(error):
                raise
            _log.warning("browser_tab_close_failed", error=truncate_middle(str(error), _LAUNCH_ERROR_CHARS))

    async def _ask_to_close(self, browser: Browser, page: Page, target: str) -> None:
        """Ask Chrome to close the tab ``target`` of ``page``, again and again until it is closed."""
        closed: asyncio.Event = asyncio.Event()
        page.once("close", lambda _: closed.set())
        cdp: CDPSession = await browser.new_browser_cdp_session()
        try:
            while not page.is_closed():
                try:
                    await cdp.send("Target.closeTarget", {"targetId": target})
                except PlaywrightError:
                    if page.is_closed():
                        return  # closed since it was last asked: Chrome has no such tab any more
                    raise
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(_CLOSE_AGAIN_S):
                        await closed.wait()
        finally:
            with contextlib.suppress(PlaywrightError):
                await cdp.detach()

    async def read_text(self, thread_id: str, ref: str | None, offset: int, max_chars: int) -> TextView:
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            # Masked before it is cut into slices, so that no slice holds a part of a value (items 493 and 533).
            page_text, cut = await self._read_held(
                tab, lambda: visible_text(tab.page, ref, _ms(self._config.action_timeout_s))
            )
            text: str = squeeze_text(
                told_cut(self.held_back_cut(thread_id, page_text, PAGE_TEXT_CHARS))
                if cut
                else self.held_back(thread_id, page_text)
            )
            return TextView(
                url=tab.page.url, text=text[offset : offset + max_chars], offset=offset, total_chars=len(text)
            )

    async def save_shown_pdfs(self, thread_id: str) -> tuple[str, ...]:
        """Save the PDFs the page of the thread's current tab shows (:func:`shown_pdfs`), which no view and no text of
        it holds, with the page's own session, and give what there is to tell of the tab then (item 4455). None is saved
        while the owner holds the Mac from the phone: the page is theirs, and what it asks its site for."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            await self._enforce_landing(tab)
            try:
                async with asyncio.timeout(_SHOWN_PDFS_S):
                    for pdf in await shown_pdfs(tab.page):
                        await self._save_shown(tab, pdf)
            except TimeoutError:
                add_note(tab, _PDFS_LATE)
            except DesktopInputPaused as pause:
                add_note(tab, f"the PDFs the page shows were not saved: {pause.message}")
            await self._let_files_land(thread)
            told: tuple[str, ...] = tuple(tab.notes)
            tab.notes.clear()
            return told

    async def _save_shown(self, tab: Tab, pdf: ShownPdf) -> None:
        """Save ``pdf``, which the page shows, unless it was asked for since the document that shows it was loaded.
        Dot's own Chrome downloads it; the Chrome of the user would put it into a folder of theirs, so there its page
        hands it over and Dot saves it. The address is judged here, as the page's other requests are: Dot is not asked
        about the download a link of a page starts. A hold asked for meanwhile waits for this one PDF, as for a step
        (:meth:`_acting`)."""
        where: str = short_address(self._shown_to(tab.page, pdf.address), _SHOWN_URL_CHARS)
        if tab.asked.get(pdf.address) == pdf.since:
            told: str = f"its file, if it has come, is in {self._downloads}; the page loaded again asks anew"
            add_note(tab, f"a PDF the page shows was asked for before: {told} ({where})")
            return
        sender: str | None = document_of(pdf.frame)
        navigation: bool = _judged_in_frame(pdf.address)
        try:
            with self._owner_hold.admit(self._owner_hold.ticket()):
                verdict: UrlVerdict = self._judge(pdf.address, navigation, _DOCUMENT_RESOURCE, None, sender, tab.page)
                if not verdict.allowed:
                    raise BrowserError(verdict.reason, {})
                tab.asked[pdf.address] = pdf.since
                if self._config.mode == "own":
                    await download_in(pdf, tab.asked)
                else:
                    given: FetchedPdf = FetchedPdf(tab.page, pdf.address, await fetch_pdf(pdf))
                    await save_held(tab, self._downloads, self._download_limits(), given)
        except BrowserError as error:
            add_note(tab, f"a PDF the page shows is not saved: {error.message} ({where})")

    async def screenshot(self, thread_id: str, hide_secrets: bool) -> Screenshot:
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            config: BrowserConfig = self._config

            async def take() -> tuple[Viewport, bytes]:
                viewport: Viewport = await self._viewport(tab)
                return viewport, await screenshot_jpeg(
                    tab.page, config.screenshot_quality, _ms(config.action_timeout_s), hide_secrets, tab.filled_values
                )

            viewport, shot = await self._read_held(tab, take)
            # Chrome's zoom is left out of Playwright's CSS pixels: the picture is redrawn at the page's own size.
            data: bytes = await asyncio.to_thread(
                jpeg_of_size, shot, viewport.width, viewport.height, config.screenshot_quality
            )
            # The model is shown the refs of the latest snapshot on the elements; the picture kept for the owner is
            # the page with none (item 1261).
            marked: bytes = await asyncio.to_thread(
                mark_screenshot, data, tab.lines, viewport.width, viewport.height, config.screenshot_quality
            )
            return Screenshot(url=tab.page.url, width=viewport.width, height=viewport.height, data=data, marked=marked)

    def _tab_of(self, thread_id: str) -> Tab | None:
        """The current tab of the thread without waiting for its lock, ``None`` when the thread has no open tab. Starts
        nothing: a thread that never used the browser has no tab."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or not thread.tabs:
            return None
        tab: Tab = thread.tabs[thread.active]
        return None if tab.page.is_closed() else tab

    async def send_input(self, thread_id: str, events: Sequence[PageEvent], hold: ScreenHold) -> InputResult:
        """Do the owner's ``events`` on the thread's current tab (item 470), which starts no Chrome. A step of the run
        that was under way when the owner took it over is waited for, up to a moment, under the thread's lock; then the
        ``hold`` must still go on (:meth:`ScreenHold.begin`), so that input sent before the owner handed the run back
        never lands after. The page is given a moment to take the batch. The last batch of a hold that ended while it
        was done lets go of what the input left pressed before the page is anyone else's (item 479). A failure of the
        page is said with its address and the kinds of the events only: what the owner types is in no error and no
        log."""
        if not self._config.remote_input:
            raise RunConflict(
                "using the page from the screen is switched off: [browser] remote_input, in "
                "Settings › Access › Browser",
                {"thread_id": thread_id},
            )
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or self._tab_of(thread_id) is None:
            raise RunConflict("the run has no page open", {"thread_id": thread_id})
        if hold.over:
            raise RunConflict("the run is not taken over", {"thread_id": thread_id})
        hold.under_way += 1
        locked: bool = False
        try:
            try:
                async with asyncio.timeout(_INPUT_WAIT_S):
                    await thread.lock.acquire()
            except TimeoutError:
                raise RunConflict(
                    "a step of the run is still going; try again in a moment", {"thread_id": thread_id}
                ) from None
            locked = True
            return await self._do_input(thread, thread_id, events, hold)
        finally:
            hold.under_way -= 1
            left: frozenset[Pressed] = hold.take_release()
            if locked:
                try:
                    await self._let_go_now(thread_id, left)
                finally:
                    thread.lock.release()
            elif left:
                # This batch never had the page, and the hold ended meanwhile: the release waits its turn for it.
                await self._let_go_logged(thread_id, left)

    async def _do_input(
        self, thread: ThreadTabs, thread_id: str, events: Sequence[PageEvent], hold: ScreenHold
    ) -> InputResult:
        """Do ``events`` on the thread's tab, under its lock, while ``hold`` goes on; the page is given
        :data:`_INPUT_DO_S` to measure itself and take them, and each step back :data:`BACK_S` more to get there."""
        tab: Tab | None = self._tab_of(thread_id)
        if tab is None:
            raise RunConflict("the run has no page open", {"thread_id": thread_id})
        if not hold.begin(events):
            raise RunConflict("the run is not taken over", {"thread_id": thread_id})
        if with_modifier(events):
            self._owner_pressed = (tab.lineage, time.monotonic())
        backs: int = sum(isinstance(event, Go) and event.to == "back" for event in events)
        try:
            async with asyncio.timeout(_INPUT_DO_S + backs * BACK_S):
                viewport: Viewport = await self._viewport(tab)
                corrected: bool = await dispatch(tab.page, viewport, events, hold)
        except Exception as error:  # noqa: BLE001 - raised again below without its words
            # A press that failed, or whose release did not come because the batch failed, leaves nothing down.
            await self._let_go_now(thread_id, pressed_in(events))
            # Whatever failed, its words may hold what the owner typed: only its kind is kept, and it is not chained,
            # so that no traceback carries it either. A page that did not answer in time is a TimeoutError.
            raise BrowserError(
                "the page did not take the input",
                {"url": tab.page.url, "events": [event.kind for event in events], "error_type": type(error).__name__},
            ) from None
        thread.last_used = time.monotonic()
        if not corrected:
            raise RunConflict(
                "nothing was corrected: the field those words went to does not have the keyboard any more;"
                " click before typing again",
                {"thread_id": thread_id},
            )
        return InputResult(
            accepted=len(events),
            url=tab.page.url,
            width=viewport.width,
            height=viewport.height,
            left_out=hold.left_out,
        )

    async def _let_go_now(self, thread_id: str, pressed: frozenset[Pressed]) -> None:
        """Let go of ``pressed`` on the thread's tab, its lock held by the caller, giving the page :data:`_LET_GO_S`; a
        page that does not take it is logged, since the press it belonged to is over and nobody waits on it."""
        tab: Tab | None = self._tab_of(thread_id)
        if tab is None or not pressed:
            return
        try:
            async with asyncio.timeout(_LET_GO_S):
                await let_go(tab.page, pressed)
        except (PlaywrightError, TimeoutError) as error:
            _log.warning(
                "screen_input_release_failed",
                thread_id=thread_id,
                url=tab.page.url,
                pressed=", ".join(sorted(pressed)),
                error_type=type(error).__name__,
            )

    async def _let_go_logged(self, thread_id: str, pressed: frozenset[Pressed]) -> None:
        try:
            await self.let_go_of_pressed(thread_id, pressed)
        except BrowserError as error:
            _log.warning("screen_input_release_failed", thread_id=thread_id, error=error.message)

    async def let_go_of_pressed(self, thread_id: str, pressed: frozenset[Pressed]) -> None:
        """Let go of the buttons and modifiers the owner's input left down (items 470 and 479), once its hold is over
        and none of its batches is under way: the thread's lock is waited for a moment, then the page is given
        :data:`_LET_GO_S`. A thread with no page has nothing to let go of; a page that is busy past the moment, or does
        not take the release, is a :class:`BrowserError`."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or self._tab_of(thread_id) is None or not pressed:
            return
        try:
            async with asyncio.timeout(_INPUT_WAIT_S):
                await thread.lock.acquire()
        except TimeoutError:
            raise BrowserError(
                "the page was busy, so what was left down was not let go of",
                {"thread_id": thread_id, "pressed": ", ".join(sorted(pressed))},
            ) from None
        try:
            tab: Tab | None = self._tab_of(thread_id)
            if tab is None:
                return
            try:
                async with asyncio.timeout(_LET_GO_S):
                    await let_go(tab.page, pressed)
            except (PlaywrightError, TimeoutError) as error:
                raise BrowserError(
                    "the page did not take the release of what was left down",
                    {
                        "url": tab.page.url,
                        "pressed": ", ".join(sorted(pressed)),
                        "error": truncate_middle(str(error), 300) or type(error).__name__,
                    },
                ) from error
        finally:
            thread.lock.release()

    def handing_over(self) -> AbstractContextManager[None]:
        """Around all of a takeover: the page made clean (:meth:`clean_for_owner`) and, on the Mac, its tab brought to
        the front (:meth:`focus`). It is refused as a whole while the owner holds the Mac from the phone, so none of it
        is done halfway; a hold asked for meanwhile waits for it."""
        return self._owner_hold.unless_held()

    async def focus(self, thread_id: str) -> str | None:
        """Bring the thread's current tab to the front of its window, for the user to take over; returns its address,
        ``None`` when the thread has no tab. Refused while the owner holds the Mac from the phone, as no window moves
        under their hand."""
        tab: Tab | None = self._tab_of(thread_id)
        if tab is None:
            return None
        with self._owner_hold.unless_held():
            await bring_to_front(tab.page)
        return tab.page.url

    async def clean_for_owner(self, thread_id: str) -> bool:
        """Give the owner who takes the run over a page that no script of the run runs in (item 554). A script of the
        run (``browser_eval``) may have left a listener in the page, or in a tab it opened, that copies what is typed,
        and the owner is sent to the browser for exactly what a run may not type itself: a password, a code, a card
        number. So when a script ran in a tab of the chat, the chat's other tabs are closed, and a page such a script
        gets into (:attr:`ThreadTabs.scripted`) is opened again from its address, as a new document: a listener lives in
        its document. A page that was the answer of a form is asked for again by its address, and the form is not sent
        again. A page no script of the run gets into stays as it is (item 4459): the address of a sign-in may work once.
        Returns whether the page was opened again; a chat no script ran in is left as it is."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or not thread.scripted or not thread.tabs:
            return False
        async with self._locked(thread_id, opens=True) as thread:
            tab: Tab | None = self._tab_of(thread_id)
            await self._close_all_but(thread, tab)
            if tab is None or not thread.scripted:
                return False
            address: str = tab.page.url
            again: bool = _got_into(thread.scripted, tab)
            if again:
                tab.lines, tab.rendered = (), ""
                await self._blank(tab.page)
            self._made_clean(thread)
            await self._close_all_but(thread, tab)
            if not again:
                add_note(tab, _SCRIPTED_ELSEWHERE_NOTE)
                return False
            add_note(tab, _SCRIPTED_NOTE)
            if address not in _BLANK_URLS and not address.startswith("about:blank"):
                try:
                    await self._navigate_checked(tab.page, address, self._config.navigation_attempts)
                except BrowserError as error:
                    add_note(tab, f"the page could not be opened again: {error.message}")
            return True

    async def _close_all_but(self, thread: ThreadTabs, kept: Tab | None) -> None:
        """Close every tab of ``thread`` but ``kept``. Asked again once the thread is made clean: a popup of an old
        tab may have joined while the others closed (item 3993); one that comes later is closed as it comes."""
        for tab in [one for one in thread.tabs if one is not kept]:
            await self._close_tab_object(thread, tab)

    def has_cast_tab(self, thread_id: str) -> bool:
        """Whether the current tab has a page to cast, without opening a browser or waiting for the chat's lock."""
        tab: Tab | None = self._tab_of(thread_id)
        if tab is None:
            return False
        url: str = tab.page.url
        return url not in _BLANK_URLS and not url.startswith("about:blank")

    async def screencast(self, thread_id: str) -> AsyncGenerator[Frame | Pointed | PointerGone | None]:
        """Frames of the thread's current tab as Chrome paints it (``Page.startScreencast``), and where Dot's pointer
        goes in it, which Chrome does not paint (item 4418), for as long as the caller reads them: a tab that does not
        change sends nothing, and ``None`` comes once a second in between so the caller can check whether it still
        wants frames. The cast follows the current tab when the model switches or closes it, waits while the thread has
        no tab yet, and ends when the browser is closed."""
        pointed: bool = False  # Whether the reader was told of a pointer in the tab before.
        # The owner watches the tab: a use of Chrome the idle close waits for (item 454).
        with self._in_use():
            while not self._closed:
                tab: Tab | None = self._tab_of(thread_id)
                if tab is None:
                    await asyncio.sleep(_CAST_POLL_S)
                    yield None
                    continue
                if pointed:
                    yield PointerGone()
                    pointed = False
                cast: _TabCast = _TabCast()
                try:
                    session: CDPSession = await tab.page.context.new_cdp_session(tab.page)
                except PlaywrightError:
                    await asyncio.sleep(_CAST_POLL_S)
                    yield None
                    continue
                try:
                    session.on("Page.screencastFrame", cast.items.put_nowait)
                    await session.send(
                        "Page.startScreencast",
                        {
                            "format": "jpeg",
                            "quality": _CAST_QUALITY,
                            "maxWidth": _CAST_MAX_EDGE,
                            "maxHeight": _CAST_MAX_EDGE,
                            "everyNthFrame": 1,
                        },
                    )
                    with watched(tab.page, cast.pointed):
                        while self._tab_of(thread_id) is tab:
                            try:
                                item: JsonObject | Pointed = await asyncio.wait_for(cast.items.get(), _CAST_POLL_S)
                            except TimeoutError:
                                yield None
                                continue
                            if isinstance(item, Pointed):
                                pointed = True
                                yield item
                                continue
                            await session.send("Page.screencastFrameAck", {"sessionId": item["sessionId"]})
                            cast.size = _cast_size(item)
                            yield Frame(url=tab.page.url, data=base64.b64decode(str(item["data"])))
                except PlaywrightError:
                    # The tab went away under the cast; the loop attaches to whatever tab is current now.
                    pass
                finally:
                    with contextlib.suppress(PlaywrightError):
                        await session.send("Page.stopScreencast")
                        await session.detach()

    async def _still_as_approved(self, tab: Tab, step: Step, approved: Mapping[str, Approved], thread_id: str) -> None:
        """Raise :class:`StepNotSent` when an element ``step`` acts on (its ref, the one it drops onto) was named on
        the card the step was approved on and now reads another role or name, is gone (item 2647), or stands in a
        document of another origin than the one it stood in when the card was made (item 4292: a route change of
        its own site, or its frame reloaded there, keeps the yes). Nothing is read for a step none of whose refs
        the card named: a batch no card showed, a step at a pixel, a key that goes where the focus is."""
        for ref in (step.ref, step.to_ref):
            if ref is None or ref not in approved:
                continue
            was: Approved = approved[ref]
            now: Element | None = await element_now(tab.page, ref, _ms(self._config.action_timeout_s), tab.frame_navs)
            reads: str | None = None
            if now != was.element:
                reads = "is gone from the page" if now is None else f"reads {now.role} {now.name!r} now"
            else:
                # Read after the snapshot, whose ref table names the element as it stands now.
                address: str | None = await document_address(tab.page, ref, _ms(self._config.action_timeout_s))
                if was.address is None or address is None:
                    reads = "could not be read again before the step"
                elif not same_page_origin(was.address, address):
                    reads = "stands on another site now"
            if reads is None:
                continue
            raise StepNotSent(
                self.held_back(
                    thread_id,
                    f"{ref} was approved as {was.element.role} {was.element.name!r} and {reads}, so the step was not "
                    "sent: the page changed since the approval; look at the page and ask again for what it shows now",
                ),
                {"ref": ref, "url": tab.page.url},
            )

    async def _not_renamed_to_pay(
        self, tab: Tab, step: Step, goes_to: str | None, approved: Mapping[str, Approved], thread_id: str
    ) -> None:
        """Raise :class:`StepNotSent` when a step no card approved would press a control that asks to pay now and did
        not in the view the step was judged by (item 4218): a checkout that drew "Pay now" over "Continue" between the
        look and the press took the press unasked. What the step presses is named as the page stands (its ref's
        control, the button Enter in a field presses, or what has the focus for a key that names no ref:
        :func:`pressed_now`). Words that view already showed there stop nothing: the policy judged them, for a key
        with no ref those of ``goes_to``, where the batch last put the focus. A step a card approved is held by
        :meth:`_still_as_approved`."""
        if not may_press(step) or step.action in ("click_at", "drag_at") or (step.ref or "") in approved:
            return
        pressed: Element | None = await pressed_now(tab.page, step.ref, submits_unnamed(step))
        if pressed is None or not label_asks_to_pay(pressed.name):
            return
        # What has the focus may be a dialog's own box, whose name is all the text in it: only a button's label counts.
        if step.ref is None and not clicking_reasons(pressed, ("button",)):
            return
        shown: list[str] = []
        if goes_to is not None:
            line: str | None = line_for_ref(tab.lines, goes_to)
            shown = [shown_under(tab.lines, goes_to)]
            if submits_field(step, parse_element(line) if line is not None else None):
                near: list[Element | None] = [parse_element(button) for button in controls_near(tab.lines, goes_to)]
                shown = [button.name for button in near if button is not None]
        if any(label_asks_to_pay(words) for words in shown):
            return
        raise StepNotSent(
            self.held_back(
                thread_id,
                f"this would press {pressed.name!r} as the page stands now, and no payment was approved for it, so it "
                "was not sent; look at the page and ask the owner for the payment it shows now",
            ),
            {"ref": step.ref, "url": tab.page.url},
        )

    async def _run_steps(
        self,
        thread: ThreadTabs,
        tab: Tab,
        steps: Sequence[Step],
        secret_field: SecretFieldCheck,
        approved: Mapping[str, Approved],
        thread_id: str,
    ) -> tuple[list[StepReport], str | None]:
        """Run ``steps`` in order, each with whether it went out and what was checked of it (item 1145). The batch
        stops at the first failure or surprise, as before; at a step whose expected result was not seen; at one whose
        page sent something the server has not answered (item 1158); after one whose expectation could not be
        looked for when steps follow it (item 1164); and before a step that acts on what the steps before it left
        when one of their own checks is not verified."""
        reports: list[StepReport] = []
        stopped: str | None = None
        unverified: int | None = None
        left: _Waits = _Waits(expected=_EXPECT_BATCH_S, sent=_SENT_BATCH_S)

        async def asked_again(field: SecretField, text: str | None) -> None:
            with self._owner_hold.set_aside():  # the question may wait for the owner's answer
                await secret_field(field, text)

        written: tuple[str, ...] = tuple(step.text for step in steps if step.text is not None)
        goes_to: list[str | None] = keys_go_to(steps, [step.ref for step in steps])
        for index, step in enumerate(steps, start=1):
            if stopped is None and unverified is not None and step.acts_on_what_was_left():
                # What to do next is said whole (item 1149): a run of the owner's wrote the field again with other
                # text, twice, where its line below showed that the field held what was meant.
                stopped = (
                    f"step {unverified}'s field is not verified to hold what was written, so step {index}, which acts "
                    "on it, was not sent: the field's line in the page below shows what it holds; if that is what "
                    f"you meant, send the steps from {index} on again without writing it again"
                )
            if stopped is not None:
                reports.append(_not_done(index, step, "skipped", "", "not_sent"))
                continue
            # The page is heard from before the step until the step's own look at it is over (:meth:`_run_one`).
            sends: _Sends = _Sends(tab.page)
            sends.start()
            unsent: int = self._form_frames.unheard(tab.page)
            try:
                self._owner_hold.ticket()
                made: _StepMade = await self._run_one(
                    thread, tab, index, step, goes_to[index - 1], asked_again, sends, left, written, approved, thread_id
                )
            except DesktopInputPaused as pause:
                # As a desktop batch: this step and the rest are not sent.
                stopped = pause.message
                reports.append(_not_done(index, step, "skipped", stopped, "not_sent"))
                continue
            finally:
                sends.stop()
                # Every step Dot ran ends with its look (item 1744): what it set off is not the page changing by itself.
                _looked(tab)
            unsent = self._form_frames.unheard(tab.page) - unsent
            reports.append(told_of_unsent_forms(made.report, unsent))
            stopped, left = made.stopped, made.left
            if stopped is None and unsent > 0 and index < len(steps):
                stopped = (
                    f"the form of step {index} was held back, so the page is not its answer and the steps after it "
                    "were not sent: look at the page first"
                )
            if stopped is None and made.unjudged and index < len(steps):
                stopped = gate_lost(index)
            if unverified is None and made.unverified:
                unverified = index
        return reports, stopped

    async def _run_one(
        self,
        thread: ThreadTabs,
        tab: Tab,
        index: int,
        step: Step,
        goes_to: str | None,
        secret_field: SecretFieldCheck,
        sends: _Sends,
        left: _Waits,
        written: Sequence[str],
        approved: Mapping[str, Approved],
        thread_id: str,
    ) -> _StepMade:
        """Run one step of a batch: its report, why the batch stops after it, whether a check of its own is not
        verified, and the waits the batch has left. ``goes_to`` is the ref the step acts on, its own or, for a key that
        names none, where the batch last put the focus; ``written`` is every text the batch writes; ``approved`` the
        elements a card named, which the step's refs are checked against right before it acts (item 2647)."""
        before: _Watch = self._watch(thread, tab)
        pulse: Pulse | None = await page_pulse(tab.page) if _moves_the_page(step) else None
        # Whether the page changed by itself since Dot last looked (item 1744): then its changes tell nothing.
        busy: bool = pulse is not None and changed_by_itself(
            pulse.quiet_ms, time.monotonic(), tab.looked_at, tab.requests != tab.looked_requests
        )
        requests: int = tab.requests
        # After the looks the step's effect is read against, which its own scroll belongs to, and before the checks.
        await aim(tab.page, step)
        try:
            named: _Sights = await self._sights_of(tab, step, written)
            await self._still_as_approved(tab, step, approved, thread_id)
            await self._not_renamed_to_pay(tab, step, goes_to, approved, thread_id)
            result: StepResult = await run_step(tab.page, step, _ms(self._config.action_timeout_s), secret_field)
            went_at: float = time.monotonic()
        except BrowserError as error:
            if tab.page.is_closed():
                # The page closed under the step (a callback that did its job, a tab the user closed): not a failure.
                closed: StepReport = _not_done(index, step, "skipped", _CLOSED_STEP_DETAIL, "unknown")
                return _StepMade(report=closed, stopped=closed_tab_stop(tab.page.url), unverified=False, left=left)
            went: Dispatch = _dispatch_of(error)
            lost: tuple[Sent, ...] = ()
            if went != "not_sent":
                # A step that may have gone out and failed (a page that left under the click): what its page sent
                # meanwhile is said, since a run told only that the step failed sends it again.
                await self._let_failed_step_show(tab)
                sends.stop()
                lost, left = await self._answers(tab, sends, left)
            detail: str = "; ".join(part for part in (_error_detail(error), sent_words(lost)) if part)
            failed: StepReport = _not_done(index, step, "failed", detail, went)
            why: str = f"step {index} failed"
            if lost:
                why += (
                    f", and its page sent {lost[0].method} {lost[0].where} while it ran: look at the page before "
                    "sending the step again"
                )
            return _StepMade(report=failed, stopped=why, unverified=False, left=left)
        except ApprovalNoted as error:
            # A yes with a note (item 1140): the step waits for the note to be read; the batch's result reads the
            # page or the screen again, which lets the yes go, so doing it again asks the owner once more.
            noted: StepReport = _not_done(
                index, step, "failed", f"Not done yet: {noted_in_batch_text(error.note)}.", "not_sent"
            )
            return _StepMade(
                report=noted, stopped="a step waits for the user's note to be read", unverified=False, left=left
            )
        except ApprovalParked as error:
            # Kept for the owner (item 482): its words say that it did not happen and waits for them.
            parked: StepReport = _not_done(index, step, "failed", error.message, "not_sent")
            return _StepMade(report=parked, stopped="a step waits for the user", unverified=False, left=left)
        except (PolicyDenied, ApprovalRejected) as error:
            # The gate refused the step at a field that takes a secret.
            refusal: str = f"Not allowed: {error.message}. Do not retry this step or look for a way around it."
            refused: StepReport = _not_done(index, step, "failed", refusal, "not_sent")
            return _StepMade(report=refused, stopped="a step was not allowed", unverified=False, left=left)
        except HandedOff as error:
            handed: StepReport = StepReport(
                index=index,
                description=describe_step(step),
                outcome="done",
                detail=f"the user handled this step themselves ({error.message})",
                dispatched="not_sent",
            )
            return _StepMade(
                report=handed,
                stopped="the user took over this step; look at the page before going on",
                unverified=False,
                left=left,
            )
        refuted: OutcomeCheck | None = next((check for check in result.checks if check.status == "contradicted"), None)
        if refuted is not None:
            # The step went out and what it wrote did not take: it failed, as a write an editor dropped does.
            dropped: StepReport = StepReport(
                index=index,
                description=describe_step(step),
                outcome="failed",
                detail=refuted.reason,
                dispatched="sent",
                checks=result.checks,
            )
            return _StepMade(report=dropped, stopped=f"step {index} failed", unverified=False, left=left)
        out: _Went = _Went(
            before=before, pulse=pulse, busy=busy, requests=requests, result=result, went_at=went_at, named=named
        )
        try:
            return await self._observe_sent(thread, tab, index, step, sends, left, out)
        except ForbiddenUrlError:
            raise
        except BrowserError as error:
            # The step went out: its report is kept and the batch stops (a review of 2026-11-19), since a run told
            # only that the call failed sent it again, a submit or a post twice.
            sends.stop()
            unobserved: StepReport = _sent_unobserved(index, step, result.checks, error)
            return _StepMade(report=unobserved, stopped=_unobserved_stop(index), unverified=False, left=left)

    async def _observe_sent(
        self,
        thread: ThreadTabs,
        tab: Tab,
        index: int,
        step: Step,
        sends: _Sends,
        left: _Waits,
        out: _Went,
    ) -> _StepMade:
        """What a step that went out came to: what it set off, what the page did, what it was expected to show and
        what its page sent. A :class:`BrowserError` raised here comes after the step went out (:meth:`_run_one`)."""
        before, pulse, busy, requests = out.before, out.pulse, out.busy, out.requests
        result, went_at, named = out.result, out.went_at, out.named
        opening: bool = False
        if step.has_side_effects():
            opening = await self._let_events_land(tab)
        effect: str = ""
        # The page's reaction, the step's check when it has none of its own (item 1744).
        reaction: OutcomeCheck | None = None
        if pulse is not None and not tab.page.is_closed():
            # Only a click is meant to focus a field; Enter pressed in one leaves it there whatever it did.
            # A click at a point names no ref, so the field it focuses is read from the page (item 1142). A click
            # on a ref, and Enter, are not: a Send that the browser answers by focusing an empty required field,
            # and Enter in one, still did nothing.
            clicked: str | None = step.ref if step.action in _MOVING_ACTIONS else None
            at_point: bool = step.action in _MOVING_ACTIONS and step.ref is None
            seen: _Effect = await self._effect(thread, tab, before, pulse, requests, clicked, at_point, busy)
            effect, reaction = seen.words, seen.check
        if result.submits and not effect.startswith(PAGE_UNCHANGED):
            # The page changed at once, and a form whose script sends it after a check of its own has sent
            # nothing yet: it is given the time a page that did not change was watched for.
            await self._let_form_send(thread, tab, before, requests, went_at)
        # What the page sends from here on is not this step's: a request it makes by itself while the step waits
        # for an answer or a sight (a connection it keeps open with POSTs) would be told as the step's.
        sends.stop()
        looked: int = tab.requests
        sights: tuple[OutcomeCheck, ...] = ()
        if named.any() and not tab.page.is_closed():
            began: float = time.monotonic()
            sights = await self._await_expected(tab, named, left.expected)
            left = replace(left, expected=max(0.0, left.expected - (time.monotonic() - began)))
            effect = effect_of_expected(effect, sights)
        # What the step's page sent is waited for, so that the steps after it do not run on a page whose server has
        # not answered, and its answer stands in the step's line (item 1158).
        sent, left = await self._answers(tab, sends, left)
        # What the step's own page sent to its own site, not a read, is the step's even on a busy page (item 1158).
        if sent and reaction is not None and reaction.status != "verified":
            reaction = page_reacted(_REQUESTED)
        surprise: str | None = describe_surprise(before, self._watch(thread, tab))
        if effect.startswith(PAGE_UNCHANGED) and (sent or looked != requests):
            # A request left just after the page had been watched: it did change, and a click that sent something
            # is not one to try again with a script (item 781). Counted up to the end of the step's own look: what
            # a page asks for by itself during the waits after it (a chat that polls) leaves the finding as it is.
            effect = ""
            # What the step's page sent to its own site, not a read, is the step's even on a busy page (item 1158).
            reaction = _reaction(_REQUESTED, busy and not sent) if pulse is not None else reaction
        if pulse is not None and (reaction is None or reaction.status != "verified") and surprise is not None:
            # The page went on after its own look, or could not be read: a new address, tab or dialog is its reaction.
            reaction = page_reacted(_what_moved_on(surprise))
        said: list[str] = [effect or result.note, sent_words(sent)]
        if result.submits and form_sent_nothing(
            asked=bool(sent) or tab.requests != requests,
            elsewhere=opening or tab.sockets > 0,
            moved_on=surprise is not None,
            told=effect.startswith(PAGE_UNCHANGED),
        ):
            said.append(_SENT_NOTHING)
        # Two reasons are one part of the line, whose parts a semicolon divides.
        said.append(not_looked_for(" and ".join(named.left_out)))
        report: StepReport = StepReport(
            index=index,
            description=describe_step(step),
            outcome="done",
            detail="; ".join(part for part in said if part),
            dispatched="sent",
            # A step that named what it expects is judged by that alone (item 1164), seen or not looked for.
            checks=_checks_of(result.checks, sights, None if step.expects() else reaction),
        )
        stopped: str | None = surprise
        if stopped is None and opening:
            stopped = _TAB_OPENING
        if stopped is None and holds_back(sights):
            stopped = (
                f"step {index} was sent, and what it was expected to show was not seen: look at the page before "
                "going on, and do not send the step again unseen"
            )
        waiting: Sent | None = unanswered(sent)
        if stopped is None and waiting is not None:
            stopped = (
                f"step {index}'s page sent {waiting.method} {waiting.where} and the server has not answered yet: "
                "do not send the step again; wait for the answer (browser_wait_text) or look again "
                "(browser_snapshot)"
            )
        return _StepMade(
            report=report,
            stopped=stopped,
            unverified=holds_back(result.checks),
            left=left,
            unjudged=step.expects() and not named.any(),
        )

    async def _let_failed_step_show(self, tab: Tab) -> None:
        """Let the page of a step that failed and may have gone out take a turn, :data:`_FAILED_TURN_S` at most, so
        that Chrome has told of a request the step set off before what was sent is read. A page that cannot take
        one is left as it is: the step's own failure is what its report says."""
        try:
            await let_page_turn(tab.page, _ms(_FAILED_TURN_S))
        except BrowserError as error:
            _log.info("browser_failed_step_turn", error=error.message, url=truncate_middle(tab.page.url, 200))

    async def _answers(self, tab: Tab, sends: _Sends, left: _Waits) -> tuple[tuple[Sent, ...], _Waits]:
        """What ``sends`` heard with the server's answers, and the waits the batch has left after waiting for them:
        :data:`_SENT_WAIT_S` at most, less when the batch has less left, never under :data:`_SENT_FLOOR_S`. An
        answer that is a new page is waited for until the page is there, within the same wait."""
        if not sends.heard() or tab.page.is_closed():
            return (), left
        asked: float = time.monotonic()
        wait: float = max(_SENT_FLOOR_S, min(_SENT_WAIT_S, left.sent))
        sent: tuple[Sent, ...] = await sends.answers(wait, partial(self._shown_to, tab.page))
        await self._let_answer_commit(tab, wait - (time.monotonic() - asked))
        return sent, replace(left, sent=max(0.0, left.sent - (time.monotonic() - asked)))

    async def _let_form_send(self, thread: ThreadTabs, tab: Tab, before: _Watch, requests: int, went_at: float) -> None:
        """Wait until the page of a form whose button was pressed at ``went_at`` sends something or moves on,
        :data:`_EFFECT_WAIT_S` after the press at most (item 1158): a form whose script checks it first (a token it
        asks for, a field it validates) sends later than the page's first change, and a line that said it sent
        nothing would have been read as a press to make again."""
        while True:
            moved: bool = (
                tab.page.is_closed()
                or tab.requests != requests
                or describe_surprise(before, self._watch(thread, tab)) is not None
            )
            if moved or time.monotonic() - went_at >= _EFFECT_WAIT_S:
                break
            await asyncio.sleep(_EFFECT_POLL_S)

    async def _let_answer_commit(self, tab: Tab, timeout_s: float) -> None:
        """Let a navigation that a step's request began commit, ``timeout_s`` at most (item 1158): the server's answer
        comes before the page is on its new address, and a batch that read the address in between went on with its
        next step on a page that was leaving. One that takes longer is left to the settling after the batch."""
        if tab.nav_idle.is_set() or tab.page.is_closed():
            return
        try:
            await asyncio.wait_for(tab.nav_idle.wait(), timeout=max(0.0, timeout_s))
        except TimeoutError:
            _log.info("browser_sent_answer_not_committed", url=truncate_middle(tab.page.url, 200), waited_s=timeout_s)

    async def _sights_of(self, tab: Tab, step: Step, written: Sequence[str]) -> _Sights:
        """What ``step`` names to expect, as it can be looked for after the step, read before the step goes. Words
        the batch itself writes, and words or an address the page shows already, would be seen after the step
        whatever it did: each is left out with why, and what else the step named is still looked for (the pre-push
        review of item 1164: one that could not tell took the other with it).

        Such a step was refused before it went (item 1145), so that the expectation could be corrected at no cost.
        Measured, the correction was a whole round trip of the model and always the same one, the step sent again
        with nothing to expect (item 1164): the step now goes, is not checked by what could not tell, and says so.
        A page that does not answer the look is still refused: that is the page's state, not the expectation's."""
        left_out: list[str] = []
        url: str | None = step.expect_url
        if url is not None and url_shows(tab.page.url, url):
            left_out.append(ADDRESS_SHOWN_BEFORE)
            url = None
        text: str | None = step.expect_text
        if text is not None and echoes_written(text, written):
            left_out.append(WRITTEN_BY_THE_BATCH)
            text = None
        if text is not None:
            try:
                shown: bool | None = await text_shown(tab.page, text)
            except BrowserError as error:
                # The look came before the step: whatever it failed on, nothing went to the page.
                raise StepNotSent(error.message, error.context) from error
            if shown is None:
                raise StepNotSent(
                    "the page did not answer when Dot looked for the expected text before the step, so nothing was "
                    "sent; take a new snapshot and try again",
                    {"url": tab.page.url},
                )
            if shown:
                left_out.append(TEXT_SHOWN_BEFORE)
                text = None
        return _Sights(text=text, url=url, left_out=tuple(left_out))

    async def _await_expected(self, tab: Tab, named: _Sights, left_s: float) -> tuple[OutcomeCheck, ...]:
        """What a step that went out was expected to show (item 1145), each waited for within what is left of
        :data:`_EXPECT_WAIT_S` and of the batch's ``left_s``: seen is verified, not seen uncertain. The address is
        waited for only once the text was seen. ``named`` holds what can tell what the step did."""
        began: float = time.monotonic()
        room: float = min(_EXPECT_WAIT_S, left_s)
        checks: list[OutcomeCheck] = []
        if named.text is not None:
            end: SightEnd = await self._sight(tab, self._text_look(tab, named.text), room)
            checks.append(judge_sight(_EXPECTED_TEXT, end, time.monotonic() - began, _LOOK_AGAIN))
        if named.url is not None and not holds_back(checks):
            left: float = max(0.0, room - (time.monotonic() - began))
            end = await self._sight(tab, self._url_look(tab, named.url), left)
            checks.append(judge_sight(_EXPECTED_URL, end, time.monotonic() - began, _LOOK_AGAIN))
        return tuple(checks)

    async def _sight(self, tab: Tab, look: _Look, timeout_s: float) -> SightEnd:
        """How a wait of at most ``timeout_s`` for what ``look`` looks for ended; with no time left, one look."""
        if timeout_s <= 0:
            return "seen" if await look(1, False) == "text" else "no_time"
        end: TextWaitEnd | Literal["still"] = await self._sight_or_still(
            tab, look, timeout_s, _TEXT_STILL_S, _TEXT_STILL_S
        )
        return "seen" if end == "text" else end

    def _text_look(self, tab: Tab, text: str) -> _Look:
        """A look for ``text`` on the page of ``tab`` and in the frames below it, for one slice of a wait."""

        async def look(slice_ms: int, watch_dialogs: bool) -> TextWaitEnd:
            end: TextWaitEnd = await wait_for_text_or_dialog(tab.page, text, slice_ms, watch_dialogs)
            if end == "timeout" and await text_in_frames(tab.page, text):
                return "text"
            return end

        return look

    def _url_look(self, tab: Tab, part: str) -> _Look:
        """A look for ``part`` in the address of ``tab`` (:func:`url_shows`), for one slice of a wait."""

        async def look(slice_ms: int, watch_dialogs: bool) -> TextWaitEnd:
            del watch_dialogs
            ends: float = time.monotonic() + slice_ms / 1000
            while not url_shows(tab.page.url, part):
                if time.monotonic() >= ends:
                    return "timeout"
                await asyncio.sleep(_URL_POLL_S)
            return "text"

        return look

    async def _effect(
        self,
        thread: ThreadTabs,
        tab: Tab,
        before: _Watch,
        pulse: Pulse,
        requests: int,
        ref: str | None,
        at_point: bool,
        busy: bool,
    ) -> _Effect:
        """What a step that should change the page did (item 739), as its report says it: nothing when the page
        changed and shows nothing new to read; what it shows new (an alert, a field it marks invalid) when it did; and,
        when nothing changed within :data:`_EFFECT_WAIT_S` (no change to its documents, no box ticked or field typed
        in, no request, no new address, tab or dialog, and, for a click at a point, the keyboard did not land in a
        field), that it did not, with what the page marks invalid, so that the run does not take a click that
        did nothing for one that worked. ``at_point`` is a click or a drag that names no ref (item 1142): the field
        it focuses is read from the page. A click on a ref uses :func:`holds_field_focus` instead, and Enter is
        neither. A page that could not be read counts as changed, and is no check.

        What changed is also the step's check (item 1744), from the same looks and no wait of its own: the page
        reacted (verified, with what changed) or did not (uncertain); on a page that changed by itself since Dot last
        looked (``busy``), a change of its content or a request is no check."""
        after: Pulse = pulse
        moved: str | None = None
        waited: float = 0.0
        while True:
            after = await page_pulse(tab.page)
            moved = _what_moved(
                pulse,
                after,
                at_point,
                tab.requests != requests,
                # A tab it made did something, though its page has not answered: told as a press that changed nothing,
                # it was made again with a script, and the site was asked twice (item 4455).
                describe_surprise(before, self._watch(thread, tab))
                or (_TAB_OPENING if len(tab.unreported) > before.opening else None),
            )
            if moved is not None or waited >= _EFFECT_WAIT_S or tab.page.is_closed():
                break
            await asyncio.sleep(_EFFECT_POLL_S)
            waited += _EFFECT_POLL_S
        if moved is None and ref is not None and await holds_field_focus(tab.page, ref):
            return _Effect(words="", check=page_reacted("the field clicked has the keyboard"))
        if moved is None:
            invalid: str = f"; fields it marks invalid: {'; '.join(after.invalid)}" if after.invalid else ""
            return _Effect(
                words=f"{_UNCHANGED_FACTS}{invalid}{_UNCHANGED_ADVICE}", check=page_did_not_react(_EFFECT_WAIT_S)
            )
        said: list[str] = [one for one in after.alerts if one not in pulse.alerts]
        marked: list[str] = [one for one in after.invalid if one not in pulse.invalid]
        parts: list[str] = []
        if said:
            parts.append(f"the page says: {' | '.join(said)}")
        if marked:
            parts.append(f"it marks invalid: {'; '.join(marked)}")
        return _Effect(words="; ".join(parts), check=None if moved == _UNREAD else _reaction(moved, busy))

    def _watch(self, thread: ThreadTabs, tab: Tab) -> _Watch:
        return _Watch(
            url=tab.page.url,
            tabs=len(thread.tabs),
            opening=len(tab.unreported),
            events=tab.events,
            closed=tab.page.is_closed(),
        )

    async def _let_events_land(self, tab: Tab) -> bool:
        """Let what a step on ``tab`` set off land before the batch goes on (item 342), and return whether a tab Chrome
        made for it is still on its way. The page takes one turn of its event loop (:func:`let_page_turn`), and a tab
        Chrome made meanwhile is waited for until its thread has it (:meth:`_let_births_land`). No fixed wait: a step
        that sets off nothing costs the turn alone, a frame of the page (measured: 13 ms after a click, against the
        40 ms grace before), and a tab whose page answers late stops the batch all the same, where the grace let the
        batch go on: Playwright reports a tab only once its page has answered (411 ms after the click for a page that
        answers in 400 ms), while Chrome tells of it before the click returns."""
        await let_page_turn(tab.page, _ms(self._config.action_timeout_s))
        return await self._let_births_land(tab)

    async def _let_births_land(self, tab: Tab) -> bool:
        """Wait until each tab Chrome made for ``tab`` has been taken in by its thread or has closed, ``_POPUP_WAIT_S``
        at most, and return whether one was still on its way then. That one is let go of, so that it holds no later
        step; it joins the thread when Playwright reports it, with its note on ``tab``."""
        try:
            async with asyncio.timeout(_POPUP_WAIT_S):
                while tab.born:
                    tab.born_changed.clear()
                    await tab.born_changed.wait()
        except TimeoutError:
            _log.warning(
                "browser_new_tab_not_taken_in",
                url=truncate_middle(tab.page.url, _LAUNCH_ERROR_CHARS),
                tabs=len(tab.born),
                waited_s=_POPUP_WAIT_S,
            )
            tab.born.clear()
            return True
        return False

    async def human_check(
        self, thread_id: str, timeout_s: float, hide_secrets: bool, guard: PressGuard | None = None
    ) -> HumanCheckOutcome:
        """Find the human check in front of the tab and pass the part of it a press can pass (item 1288).

        ``guard`` is put to before every press, with the pixel it would land on and what the check says, so that its
        caller weighs the click as the policy weighs a ``click_at`` (item 1252)."""
        async with self._acting(thread_id, opens=False) as thread:
            tab: Tab = await self._current_tab(thread)
            await self._enforce_landing(tab)

            async def still_ours(x: float, y: float, said: str, around: str) -> None:
                self._owner_hold.ticket()
                if guard is not None:
                    with self._owner_hold.set_aside():
                        await guard(x, y, said, around)

            challenged = partial(self._is_challenge, tab)
            # Answered as a challenge (by the site's own words, not only the title): a new page is to come.
            stood: bool = tab.challenged
            outcome: HumanCheckOutcome = await pass_human_check(tab.page, timeout_s, still_ours, challenged)
            if stood and outcome.result == "none":
                # The challenge page went on between the call and its first read.
                outcome = went_on(outcome.seconds)
            if outcome.result != "passed":
                return self._counted(thread_id, tab.page.url, outcome, await self._is_challenge(tab))
            if stood:
                await self._wait_gone_on(tab)
            # A page whose check passed often loads again on its own: the view is read once it has.
            await self._settle(tab)
            current: Tab = await self._current_tab(thread)
            await self._enforce_landing(current)
            view: PageView = (
                await self._changes_view(thread, current, hide_secrets)
                if current is tab
                else await self._settled_view(thread, current, hide_secrets)
            )
            still: bool = stood and current.challenged
            if still:
                # The widget was done with, and the site still asks: that try did not pass it.
                outcome = outcome.model_copy(update={"result": "unfinished", "note": "the page is still the challenge"})
            return self._counted(thread_id, view.url, outcome.model_copy(update={"view": view}), still)

    async def _wait_gone_on(self, tab: Tab) -> None:
        """Wait, at most :data:`_CHALLENGE_GO_ON_S`, for a challenge page whose widget is done with to go on: it loads
        the page it stood before some seconds later (item 4071)."""
        for _ in range(int(_CHALLENGE_GO_ON_S / _CHALLENGE_GO_ON_POLL_S)):
            if not tab.challenged:
                return
            await asyncio.sleep(_CHALLENGE_GO_ON_POLL_S)

    async def _view_once_gone_on(self, thread_id: str, hide_secrets: bool) -> PageView:
        """The page of the thread's tab after :meth:`_wait_gone_on`, gone on or not."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            await self._wait_gone_on(tab)
            await self._enforce_landing(tab)
            return await self._full_view(thread, tab, hide_secrets)

    async def _is_challenge(self, tab: Tab) -> bool:
        """Whether ``tab``'s page is a challenge now: its answer said so, or its title does (item 4071)."""
        return tab.challenged or challenge_title(await self._tab_title(tab))

    def _counted(self, thread_id: str, url: str, outcome: HumanCheckOutcome, challenged: bool) -> HumanCheckOutcome:
        """``outcome`` with how many tries in a row have left a check of ``url``'s host standing for the chat, this one
        counted (items 4071, 4080). A check that passed or is gone starts the count again, unless the page is still a
        challenge page. A picture to solve is the check going on, no failed try; the next one says that the answer to
        it did not pass."""
        key: tuple[str, str] = (thread_id, urlsplit(url).hostname or "")
        if outcome.result in ("none", "passed") and not challenged:
            self._check_tries.pop(key, None)
            return outcome
        before: _CheckTries = self._check_tries.get(key, _NO_TRIES)
        asks: bool = outcome.result == "challenge"
        failed: bool = not asks or before.asked
        failures: int = before.failures + 1 if failed else before.failures
        self._check_tries[key] = _CheckTries(failures=failures, asked=asks, whole_page=challenged)
        return outcome.model_copy(update={"failures": failures}) if failed else outcome

    def _read_unchallenged(self, thread: ThreadTabs, url: str) -> None:
        """A page of ``url``'s host was read with no challenge: the count of the tries that left a challenge page
        standing there starts again, however the page got past it (item 4071). A check inside a page is not known to be
        gone by that."""
        host: str = urlsplit(url).hostname or ""
        for key, tries in list(self._check_tries.items()):
            if tries.whole_page and key[1] == host and self._threads.get(key[0]) is thread:
                del self._check_tries[key]

    def _require_not_handed_over(self) -> None:
        """Refuse what would start or take Dot's Chrome while a plain window of the owner's has its profile."""
        if self._handed_over is not None:
            raise BrowserError(
                "Dot's browser is in a plain window where the owner passes a check, and comes back when that ends: "
                "wait and try again, and do not close that window",
                {"url": self._shown(self._handed_over)},
            )

    def require_window(self, url: str) -> None:
        """Refuse a page that no plain window can take to the owner (:meth:`hand_off`): an address the rules forbid,
        and any page of a browser that is not Dot's own Chrome on a profile it keeps."""
        self._require_allowed(url)
        if self._config.mode != "own":
            raise BrowserError(
                "browser_handoff opens Dot's own Chrome in a plain window; in your Chrome, pass the check in its tab",
                {"mode": self._config.mode},
            )
        if self._incognito():
            raise BrowserError("Incognito keeps nothing, so a check passed in a plain window would be forgotten", {})

    async def hand_off(
        self,
        thread_id: str,
        url: str,
        timeout_s: float,
        hide_secrets: bool,
        tell: Callable[[], Awaitable[None]],
        challenge: str | None,
        owner_wrote: Callable[[], bool],
    ) -> HandoffOutcome:
        """Open ``url`` for the owner, who is ready for it, in a plain Chrome window on Dot's profile
        (:mod:`dotagent.browser.handoff`) until its check is passed, they close the window or write in the chat
        (``owner_wrote``), or ``timeout_s`` passes; then open it in Dot's browser again (items 4071, 4080). ``tell``
        tells the owner once the window is up; ``challenge`` is the title of the challenge page that was left to them,
        ``None`` for a check inside a page, which is passed when the window ended in time (its page says nothing). Dot's
        Chrome is closed meanwhile, so the call is refused while another chat's run works in it, and every tab of Dot's
        is gone after it. The owner may hold the Mac from the phone all along: the window is for their hand. While they
        go on holding it after the window, Dot's browser opens nothing, and the outcome has no view."""
        self.require_window(url)
        self._owner_hold.refuse_while_unfinished()
        started: float = time.monotonic()
        with self._in_use():
            async with self._launch_lock:
                if self._closed:
                    raise BrowserError("the browser session was closed", {})
                self._require_not_handed_over()
                busy: list[JsonValue] = [
                    chat for chat in threads_in_use(self._threads, self._kept()) if chat != thread_id
                ]
                if busy:
                    raise BrowserError(
                        "other chats are at work in Dot's browser, which browser_handoff closes: try again once they "
                        "are done",
                        {"threads": busy},
                    )
                seen: str | None = await self.challenge_title_at(thread_id, url) or challenge
                await self._let_go()
                self._handed_over = url
            try:
                await self._wait_profile_free()
                ended: WindowEnd = await self._pass_in_window(url, timeout_s, tell, seen, owner_wrote)
            finally:
                self._handed_over = None
        self._check_tries.pop((thread_id, urlsplit(url).hostname or ""), None)
        if not await self._given_back():
            return HandoffOutcome(
                passed=ended.passed,
                note=ended.how,
                timed_out=ended.timed_out,
                seconds=time.monotonic() - started,
                view=None,
            )
        view: PageView = await self.open_url(thread_id, url, hide_secrets)
        if view.challenge:
            # Dot's browser may pass it by itself some seconds later, now that the profile holds what the window kept.
            view = await self._view_once_gone_on(thread_id, hide_secrets)
        return HandoffOutcome(
            passed=not view.challenge and (ended.passed or seen is not None),
            note=f"{ended.how}, and Dot's browser is still shown the challenge" if view.challenge else ended.how,
            timed_out=ended.timed_out,
            seconds=time.monotonic() - started,
            view=view,
        )

    async def _given_back(self) -> bool:
        """Wait, ``_GIVEN_BACK_WAIT_S`` at most, while the owner holds the Mac from the phone, from where they may have
        passed the check (item 4080): Dot's Chrome opens nothing under their hand. Whether they gave it back."""
        deadline: float = time.monotonic() + _GIVEN_BACK_WAIT_S
        while not self._owner_hold.agent_may_send_input:
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(_CHROME_EXIT_POLL_S)
        return True

    async def challenge_title_at(self, thread_id: str, url: str) -> str | None:
        """The title of the challenge page the chat's tab stands on for ``url``'s host, in whatever language Chrome
        asked for it; ``None`` when it stands on none."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or not thread.tabs:
            return None
        tab: Tab = thread.tabs[thread.active]
        if not tab.challenged or urlsplit(tab.page.url).hostname != urlsplit(url).hostname:
            return None
        return await self._tab_title(tab)

    async def _wait_profile_free(self) -> None:
        """Wait until the Chrome just closed has let go of the profile, so that no second Chrome opens on it."""
        for _ in range(int(_CHROME_EXIT_WAIT_S / _CHROME_EXIT_POLL_S)):
            if await asyncio.to_thread(profile_holder_pid, self._profile) is None:
                return
            await asyncio.sleep(_CHROME_EXIT_POLL_S)
        raise BrowserError(
            "the Dot browser profile is open in another window; close it and try again",
            {"profile": str(self._profile)},
        )

    async def _pass_in_window(
        self,
        url: str,
        timeout_s: float,
        tell: Callable[[], Awaitable[None]],
        seen: str | None,
        owner_wrote: Callable[[], bool],
    ) -> WindowEnd:
        """Open ``url`` in the plain window, tell the owner, wait, and quit the window so Chrome writes what it
        holds; how the wait ended."""
        since: float = time.time()
        pid: int = await open_window(self._profile, url, self._config.channel)
        try:
            await tell()
            ended: WindowEnd = await wait_passed(self._profile, url, since, pid, timeout_s, seen, owner_wrote)
            _log.info("browser_handoff_ended", url=self._shown(url), how=ended.how)
            return ended
        finally:
            await close_window(self._profile, pid)

    async def act(
        self,
        thread_id: str,
        steps: Sequence[Step],
        accept_confirms: bool,
        secret_field: SecretFieldCheck,
        hide_secrets: bool,
    ) -> ActOutcome:
        """Run the steps in order against the latest snapshot; stop at the first failure or surprise. ``secret_field``
        decides what a step does at a field that takes a secret: a step it refuses fails and stops the batch, and one
        the user takes over stops it too."""
        return await self.act_as_approved(thread_id, steps, accept_confirms, secret_field, hide_secrets, {})

    async def act_as_approved(
        self,
        thread_id: str,
        steps: Sequence[Step],
        accept_confirms: bool,
        secret_field: SecretFieldCheck,
        hide_secrets: bool,
        approved: Mapping[str, Approved],
    ) -> ActOutcome:
        """:meth:`act` for a batch the owner or the main model said yes to on a card that named its elements (item
        2647): right before a step acts on a ref of ``approved``, the page is read again, and a step whose element no
        longer has the role and name the card named (a page that swapped "Cancel" for "Delete account" while the card
        waited) is not sent, and the batch stops there saying so."""
        async with self._acting(thread_id, opens=False) as thread:
            tab: Tab = await self._current_tab(thread)
            # Before a step as well as after (item 554): a page that went to a URL the rules forbid since it was last
            # read takes no click.
            await self._enforce_landing(tab)
            tab.accept_confirms = accept_confirms
            try:
                reports, stopped = await self._run_steps(thread, tab, steps, secret_field, approved, thread_id)
            finally:
                tab.accept_confirms = False
            current: Tab = await self._current_tab(thread)
            unsettled: str | None = await self._settle_acted(current)
            done: str | None = _steps_said(reports)
            await _landing_after(self._enforce_landing(current), done)
            view: PageView = await _read_after(
                self._changes_view(thread, current, hide_secrets)
                if current is tab
                else self._settled_view(thread, current, hide_secrets),
                done,
            )
            if unsettled is not None:
                view = view.model_copy(update={"notes": (*view.notes, unsettled)})
            return ActOutcome(steps=tuple(reports), stopped=stopped, view=view)

    async def scroll(
        self,
        thread_id: str,
        direction: Literal["down", "up", "top", "bottom"],
        pixels: int | None,
        ref: str | None,
        hide_secrets: bool,
    ) -> PageView:
        """Scroll the current tab by ``pixels``, or by most of the page area the model sees when ``pixels`` is None."""
        async with self._acting(thread_id, opens=False) as thread:
            tab: Tab = await self._current_tab(thread)
            await self._enforce_landing(tab)
            viewport: Viewport = await self._viewport(tab)
            distance: int = pixels if pixels is not None else round(viewport.height * _SCROLL_SHARE)
            await scroll_page(
                tab.page, direction, distance, ref, viewport.width, viewport.height, _ms(self._config.action_timeout_s)
            )
            # scroll_page returned once the wheel moved the page (item 1029); the settle waits out what it set off.
            await self._settle(tab)
            return await self._changes_view(thread, tab, hide_secrets)

    async def wait_text(self, thread_id: str, text: str, timeout_s: float, hide_secrets: bool) -> TextWait:
        """Wait until ``text`` is visible on the current tab, at most ``timeout_s``; the page is shown either way.
        After a wait that timed out the page is shown as it is, without a settle that could outlast the wait. A
        navigation still pending then holds the reading until it commits, so the URL rules are checked again once the
        page is read."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            # Not waited on a page that went to a URL the rules forbid (item 554): the answer would tell what it shows.
            await self._enforce_landing(tab)
            started: float = time.monotonic()
            end: TextWaitEnd | Literal["still"] = await self._text_or_still(tab, text, timeout_s)
            appeared: bool = end == "text"
            waited_s: float = time.monotonic() - started
            if appeared:
                await self._settle(tab)
            elif not tab.nav_idle.is_set():
                add_note(tab, _STILL_LOADING)
            await self._enforce_landing(tab)
            view: PageView = await self._changes_view(thread, tab, hide_secrets)
            await self._enforce_landing(tab)
            ended_by: str | None = _DIALOG_OPENED if end == "dialog" else None
            still_s: float | None = _TEXT_STILL_S if end == "still" else None
            return TextWait(appeared=appeared, waited_s=waited_s, view=view, ended_by=ended_by, still_s=still_s)

    async def _text_or_still(self, tab: Tab, text: str, timeout_s: float) -> TextWaitEnd | Literal["still"]:
        """What ended a wait of at most ``timeout_s`` for ``text`` (:func:`wait_for_text_or_dialog`), or ``"still"``:
        the page stood still once the wait had gone on for a while (item 774, :data:`_TEXT_STILL_S`)."""
        return await self._sight_or_still(
            tab, self._text_look(tab, text), timeout_s, _TEXT_STILL_AFTER_S, _TEXT_STILL_S
        )

    def sends_of(self, thread_id: str) -> int:
        """How often the pages of the chat's tabs sent their site something, other than reads (item 4092)."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        return 0 if thread is None else sum(tab.sends for tab in thread.tabs)

    async def until_still(self, thread_id: str, timeout_s: float, still_s: float) -> bool:
        """Wait until the chat's current tab stood still for ``still_s``, at most ``timeout_s`` (item 4092), and say
        whether it did: for the sleep of a code that just opened a page or acted on one, which is a guess of how long
        the page takes. Nothing of the page is told. A chat with no tab, and a page that is never still, wait the whole
        time. The tab is only looked at, not kept from others: the owner can take the page over meanwhile."""
        tab: Tab | None = self._tab_of(thread_id)
        if tab is None:
            await asyncio.sleep(timeout_s)
            return False

        async def nothing(slice_ms: int, watch_dialogs: bool) -> TextWaitEnd:
            del watch_dialogs
            await asyncio.sleep(min(slice_ms / 1000, _PAGE_LOOK_S))
            return "timeout"

        return await self._sight_or_still(tab, nothing, timeout_s, 0.0, still_s) == "still"

    async def _sight_or_still(
        self, tab: Tab, look: _Look, timeout_s: float, still_after_s: float, still_s: float
    ) -> TextWaitEnd | Literal["still"]:
        """What ended a wait of at most ``timeout_s`` for what ``look`` looks for, or ``"still"``: the page stood
        still for ``still_s`` once the wait had gone on for ``still_after_s``. The page is looked at between
        short waits, each ending by its own time, so that none is left waiting in the page; a page whose changes
        cannot be read is never taken for still."""
        started: float = time.monotonic()
        ends: float = started + timeout_s
        # A navigation under way (a click that leaves for a slow page) holds every question to the page until it
        # commits: it is waited for within the wait, and one that outlasts it ends the wait as its time does (item
        # 1035). Asked while it began, the page's dialogs were not counted in time and the wait failed after 2 s. A
        # page whose script holds its main thread (X, Google Cloud) does not say either, and is asked again within the
        # wait's time (item 1134).
        while True:
            if time.monotonic() >= ends:
                return "timeout"
            if not tab.nav_idle.is_set():
                try:
                    await asyncio.wait_for(tab.nav_idle.wait(), timeout=max(0.0, ends - time.monotonic()))
                except TimeoutError:
                    return "timeout"
            try:
                no_dialog: bool | None = await no_dialog_open(tab.page)
            except BrowserError:
                if tab.nav_idle.is_set():
                    raise
                continue
            if no_dialog is not None:
                watch_dialogs: bool = no_dialog
                changes: int | None = (await page_pulse(tab.page)).changes
                break
        requests: int = tab.requests
        moved: float = started
        while True:
            left: float = ends - time.monotonic()
            if left <= 0:
                return "timeout"
            # Playwright waits without end for a time of 0 ms: a slice is at least one.
            end: TextWaitEnd = await look(max(1, _ms(min(_TEXT_SLICE_S, left))), watch_dialogs)
            if end != "timeout":
                return end
            now: float = time.monotonic()
            # The page is not read once the time is spent: its frames could take a second more than was asked.
            if now >= ends:
                return "timeout"
            seen: int | None = (await page_pulse(tab.page)).changes
            # A request begun since the last look is the page at work too: one that polls its server every few seconds
            # with short requests is rarely seen with one under way.
            busy: bool = tab.requests != requests or tab.fetches > 0 or tab.sockets > 0 or not tab.nav_idle.is_set()
            if seen is None or seen != changes or busy:
                changes, requests, moved = seen, tab.requests, now
            elif now - moved >= still_s and now - started >= still_after_s:
                return "still"

    def _refuse_fill(self, url: str, fills_on: Callable[[str], bool], kinds: Sequence[VaultFieldKind]) -> None:
        """Raise when a fill of ``kinds`` into the page at ``url`` is refused whatever the tabs: the page is not one of
        the login's sites, or a password or a code would go into the owner's Chrome."""
        if not fills_on(url):
            raise BrowserError(
                "this page is not one of the sites the fill was asked for: Dot fills a login only on its own site",
                {"url": url},
            )
        if self._config.mode == "attach" and any(kind != "username" for kind in kinds):
            # The owner's Chrome sends its requests unguarded: nothing would keep a value out of an address.
            raise BrowserError(
                "in your own Chrome Dot fills no password or code, since it does not guard what that Chrome sends: "
                "your password manager fills them there, or switch to Dot's own Chrome in Settings › Access › Browser",
                {"url": url},
            )

    def before_login(self, thread_id: str, fills_on: Callable[[str], bool]) -> str | None:
        """Why no login goes into the chat's current page as it stands, and what would be closed and loaded again for
        one (item 4459): a script of the run ran in it, or gets into it from where it ran. ``None`` when none does. The
        fill refuses for the same reason (:func:`_login_in_reach`), and for no other of this kind."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or not thread.tabs:
            return None
        near: bool = _login_in_reach(thread.scripted, thread.tabs[thread.active], fills_on)
        return _no_login_yet(thread) if near else None

    async def fresh_for_login(
        self, thread_id: str, fills_on: Callable[[str], bool], kinds: Sequence[VaultFieldKind]
    ) -> PageView | None:
        """Make the chat's current page one a login may be filled into (item 697), or say it is one already: ``None``
        when no script of the run gets into it (:meth:`before_login`). Else every tab of the chat closes and the page's
        address is opened in a new tab, as a new document with no history, where no script of the run ran and none can
        come back from Chrome's cache of pages; the page is returned, its refs the ones a fill goes on with. A page that
        was the answer of a form is asked for again by its address, and the form is not sent again. A fill that would be
        refused on that page anyway (another site, a password in the owner's Chrome) is refused first, with no tab
        closed. The run asks for this once it was told of it."""
        if self.before_login(thread_id, fills_on) is None:
            return None
        async with self._acting(thread_id, opens=True) as thread:
            if self.before_login(thread_id, fills_on) is None:
                return None
            address: str = thread.tabs[thread.active].page.url
            self._refuse_fill(address, fills_on, kinds)
            fresh: Tab = await self._create_tab(thread)
            await self._close_all_but(thread, fresh)
            self._made_clean(thread)
            await self._close_all_but(thread, fresh)
            add_note(fresh, _FRESH_FOR_LOGIN_NOTE)
            if address not in _BLANK_URLS and not address.startswith("about:blank"):
                try:
                    fresh.status = (
                        await self._navigate_checked(fresh.page, address, self._config.navigation_attempts)
                    ).status
                except BrowserError as error:
                    add_note(fresh, f"the page could not be opened again: {error.message}")
            await self._settle(fresh)
            await self._enforce_landing(fresh)
            capture: _Capture = await self._capture_loaded(fresh, True)
            return await self._assemble(thread, fresh, capture, capture.rendered, "full")

    async def fill_from_vault(
        self, thread_id: str, fills: Sequence[VaultFill], fills_on: Callable[[str], bool], asked: str
    ) -> PageView:
        """Fill a login of the owner's password manager or of Dot's vault into the thread's current tab (items 493 and
        621), each part into its field, once the page is one of the login's sites (``fills_on`` of its address) and
        each field one its part may go into, in a document of those sites (:func:`fill_login_field`). A page a script
        of the run gets into is refused (:meth:`before_login`): the script may have left a listener that copies what is
        typed. The values are the thread's to mask from the moment one may be in the page, so that a fill that fails
        half way leaves masked what went in, and no script of the run gets into the tab until Dot opens an address there
        (:meth:`_keep_off_logins`); a field refused before anything went in leaves neither. What changed on the page is
        shown with its secret fields hidden, in every mode, and with the value of every field Dot filled. From the first
        value on, what Dot does by what a value is (keeping it out of the addresses a page sends, marking a field again)
        is done to the documents of the origin of the field it was typed into, in this tab, alone (:class:`HeldValue`),
        and no longer than no script of the run is there. ``asked`` is the address the
        fill was asked for: a page that wrote itself another since is not filled, even on the same site (item 3813).
        It is read just before the first value goes in, once its field was waited for and passed, and not again: a
        sign-in page may change its own address as its first field is typed into (item 3815)."""
        async with self._acting(thread_id, opens=False) as thread:
            tab: Tab = await self._current_tab(thread)
            await self._enforce_landing(tab)
            self._refuse_fill(tab.page.url, fills_on, [fill.kind for fill in fills])
            tied: list[Tab] = _tied(thread, tab)
            await _name_windows(tied)
            for place, fill in enumerate(fills):
                value: str = fill.value.get_secret_value()

                def typing(
                    document: str, typed: str = value, kind: VaultFieldKind = fill.kind, first: bool = place == 0
                ) -> None:
                    self._owner_hold.ticket()  # the wait for the field may have been long
                    if first and tab.page.url != asked:
                        raise BrowserError(
                            "nothing was filled: the page changed since this call was asked for; look at the page and "
                            "call again",
                            {"asked": asked, "url": tab.page.url},
                        )
                    # From here the value may be in the page: masked, no script gets into the tab, and no request a
                    # page sends carries a password or a code in its address. It is scoped to the origin of the
                    # document that holds the field it goes into, not to every site the login names, and to this tab:
                    # what Dot does by what it is, it does to the documents of that origin in the tab where no script
                    # of the run runs, and to no other (any other tab, of this chat or another, may run one).
                    scope: SameOrigin | None = SameOrigin.of(document)
                    if scope is None:
                        raise BrowserError("the field is in a document that is no site's", {"url": tab.page.url})
                    # Asked right before each value goes in: a frame of the page may have gone elsewhere meanwhile.
                    if _login_in_reach(thread.scripted, tab, fills_on):
                        raise BrowserError(_no_login_yet(thread), {"url": tab.page.url})
                    held: HeldValue = HeldValue(typed, scope)
                    now: float = time.monotonic()
                    if kind in _MASKED_PARTS:
                        self._vault_values.setdefault(thread_id, {})[typed] = now + FILLED_KEPT_S
                    if kind in _KEPT_OUT_OF_ADDRESSES:
                        until: float = now + _CODE_HELD_S if kind in _KEPT_OUT_FOR_A_WHILE else math.inf
                        # Named in a refusal or a log line as a mask, whatever tab: nothing is decided by this list.
                        self._vault_secrets = {one: ends for one, ends in self._vault_secrets.items() if ends > now}
                        self._vault_secrets[typed] = max(until, self._vault_secrets.get(typed, until))
                        # Judged in this tab alone.
                        kept: dict[HeldValue, float] = {
                            one: ends for one, ends in self._kept_out.get(tab.page, {}).items() if ends > now
                        }
                        kept[held] = max(until, kept.get(held, until))
                        self._kept_out[tab.page] = kept
                    if kind in _REMARKED_PARTS:
                        tab.filled_values.add(held)
                    if self._config.mode == "own":
                        self._filled_profiles.add(self._profile)
                    tab.vault_held = True
                    _hold_login(tied, tab.filled_values)

                await fill_login_field(
                    tab.page,
                    fill.ref,
                    fill.kind,
                    value,
                    fills_on,
                    typing,
                    payment_field if fill.from_card else any_field,
                    _ms(self._config.action_timeout_s),
                )
            await self._settle(tab)
            await self._enforce_landing(tab)
            return await self._changes_view(thread, tab, True)

    def vault_values(self, thread_id: str) -> frozenset[str]:
        """The values filled into the thread's pages from the password manager (item 493), which no result of the
        browser tools shows."""
        return frozenset(self._vault_values.get(thread_id, ()))

    def held_back(self, thread_id: str, text: str, *, held: Held | None = None) -> str:
        """``text`` without what no result of the thread's browser tools shows: the values filled into its pages from
        the password manager (item 493), and the cookies of the sites its scripts ran in, long enough to be a session
        (item 533): a script that read them, or wrote one into a page or an address, may not hand them to the model.
        Everything the tools hand to a model, or to a judge, goes through here. A batch of texts masked in one go
        passes the ``held`` it read once (:meth:`_held`), so the secrets Dot holds are read once for the batch and
        not once a line (item 3988)."""
        return masked_each(text, self._held(thread_id) if held is None else held)

    def _held(self, thread_id: str) -> Held:
        filled: Collection[str] = self._vault_values.get(thread_id, ())
        cookies: Collection[str] = self._cookie_values.get(thread_id, ())
        # The other secrets Dot holds are masked in every tool's result after this (agent/executor.py). They stand here
        # too, as a short value masked inside one would break it, and that pass would not find it (item 3850).
        others: tuple[str, ...] = tuple(
            value
            for value in known_secrets(filled=True)
            if len(value) >= KNOWN_SECRET_MIN_CHARS and value not in filled and value not in cookies
        )
        return ((filled, MASK), (cookies, HIDDEN_VALUE), (others, SECRET_MASK))

    def held_back_cut(self, thread_id: str, text: str, most: int, *, held: Held | None = None) -> str:
        """:meth:`held_back` of a ``text`` that was cut short in the page, at most ``most`` characters of it, with no
        part of a value left where it was cut (:func:`cut_masked`)."""
        held = self._held(thread_id) if held is None else held
        longest: int = max(longest_form(values) for values, _ in held)
        return cut_masked(text, lambda part: masked_each(part, held), longest, most)

    def keep_cookies(self, thread_id: str, values: Collection[str]) -> None:
        """Hold back ``values``, cookies a script of the thread's could read, from all its results from now on."""
        self._cookie_values.setdefault(thread_id, set()).update(values)

    def holds_back(self, thread_id: str) -> bool:
        """Whether anything is held back from the thread's results (:meth:`held_back`)."""
        return bool(self._vault_values.get(thread_id) or self._cookie_values.get(thread_id))

    def mask_held(self, thread_id: str, error: DotError) -> None:
        """Take what :meth:`held_back` holds back out of ``error``'s words and context, which the model reads, and then
        shorten the addresses in its context (item 4455)."""
        mask_error(error, self._held(thread_id))
        error.context = {
            key: short_address(told, _SHOWN_URL_CHARS)
            if isinstance(told, str) and told.startswith(("http://", "https://"))
            else told
            for key, told in error.context.items()
        }

    async def _guard_payments(self, thread: ThreadTabs) -> None:
        """Put the payment guard (:mod:`dotagent.browser.payment_guard`, item 2976) into every document of the chat's
        tabs, before a script runs there, in every approval mode, yolo and free mode too: a script's press passes no
        payment's ask. In Dot's own Chrome the first script of a browser context also puts it among the context's
        init scripts, so every document loaded after (a frame, a window a script opens, the next page) has it from
        its start, and each keeps it for its life, against a timer or a listener a script leaves behind. In the
        Chrome of the user nothing context-wide is put in (item 4050): a binding waits on every tab of the context,
        a tab of the owner's with a question up among them, and an init script of the context would enter the
        owner's tabs. Each tab of Dot's carries the guard alone (:meth:`_guard_page`): the chat's tabs here, and a
        tab taken in from now on as it is taken in (:meth:`_register`), this call being what says a script has run
        in the connection."""
        context: BrowserContext = await self._ensure_context()
        if self._config.mode == "attach":
            # Each page's own lock, and no session lock: a tab of this chat that does not answer fails this
            # script within the limit, and no other chat waits on it.
            for tab in list(thread.tabs):
                try:
                    await self._guard_page(tab.page, self._config.action_timeout_s)
                except PlaywrightError as error:
                    # A tab that closed meanwhile has no document to guard, as :func:`put_in_every_frame` has it.
                    if not tab.page.is_closed():
                        raise BrowserError(
                            "putting Dot's payment guard into the tab failed: let the page settle and try again",
                            {"url": tab.page.url, "error": truncate_middle(str(error), _LAUNCH_ERROR_CHARS)},
                        ) from error
        else:
            # Each is marked once it is in: a second binding would be refused, and an init script that failed to
            # go in is tried again by the next call, which fails until it is in.
            async with self._guard_lock:
                if self._guard_bound is not context:
                    await context.expose_binding(PAYMENT_GUARD_BINDING, self._press_stopped)
                    self._guard_bound = context
                if self._guarded_context is not context:
                    await context.add_init_script(PAYMENT_GUARD_SCRIPT)
                    self._guarded_context = context
        await put_in_every_frame([tab.page for tab in thread.tabs], PAYMENT_GUARD_SCRIPT, self._config.action_timeout_s)
        # Only once the guard is in: a first script whose guard could not go in has not run, and a tab taken in
        # after it must not carry the guard before any script (item 4050).
        self._script_ran = True

    async def _guard_page(self, page: Page, timeout_s: float) -> None:
        """Give one tab of Dot's in the Chrome of the user the payment guard for its documents to come, and hear
        its stopped presses on its console (item 4050). The page's own lock is held, no other's: a page whose
        renderer is busy never answers ``add_init_script``, and held across the session's lock one such popup
        stopped every chat. The console listener is bound once, before that wait, so a press stopped in a
        document the guard already reached is heard however the wait ends. Marked once it is in: an init script
        that failed to go in, or did not answer within ``timeout_s``, is tried again by the next call, which fails
        until it is in."""
        if page in self._payment_guarded_pages:
            return
        async with self._page_guard_locks.setdefault(page, asyncio.Lock()):
            if page in self._payment_guarded_pages:
                return
            if page not in self._guard_listening_pages:
                page.on("console", partial(self._guard_told, page))
                self._guard_listening_pages.add(page)
            try:
                async with asyncio.timeout(timeout_s):
                    await page.add_init_script(PAYMENT_GUARD_SCRIPT)
            except TimeoutError as error:
                raise BrowserError(
                    "putting Dot's payment guard into the tab took too long: wait for the page to settle and try again",
                    {"url": page.url, "timeout_s": timeout_s},
                ) from error
            self._payment_guarded_pages.add(page)

    def _guard_told(self, page: Page, message: ConsoleMessage) -> None:
        """A console line of a tab of Dot's: one that begins with the guard's token tells of a stopped press, and
        nothing else of the page's is read here."""
        if message.text.startswith(PAYMENT_GUARD_TELL):
            self._note_stopped(page)

    def _press_stopped(self, source: dict[str, object], payload: str) -> None:
        """What the guard in a page tells: it stopped a press a page script made on a control that pays."""
        page: object | None = source.get("page")
        if not isinstance(page, Page):
            _log.warning("browser_payment_press_stopped_unplaced", told_chars=len(payload))
            return
        self._note_stopped(page)

    def _note_stopped(self, page: Page) -> None:
        """Count a stopped press the guard told of in ``page``, however it told it."""
        stopped: int = self._stopped_presses.get(page, 0) + 1
        self._stopped_presses[page] = stopped
        # The page's words are not logged, only that presses were stopped and where; a timer a script left behind may
        # press every few milliseconds, so the log says the 1st, 2nd, 4th, 8th… of a page.
        if stopped & (stopped - 1) == 0:
            _log.warning("browser_payment_press_stopped", url=page.url, stopped=stopped)

    def _stopped_in(self, thread: ThreadTabs) -> int:
        """How many presses on a control that pays the guard has stopped in the pages of the chat's tabs."""
        return sum(self._stopped_presses.get(tab.page, 0) for tab in thread.tabs)

    async def run_script(
        self, thread_id: str, script: str, timeout_s: float, hide_secrets: bool, refs: Sequence[str] = ()
    ) -> ScriptRun:
        """:meth:`run_script_on` whatever page the tab is on, for a script nobody was asked about."""
        return await self.run_script_on(thread_id, script, timeout_s, hide_secrets, refs, _any_page)

    async def run_script_on(
        self,
        thread_id: str,
        script: str,
        timeout_s: float,
        hide_secrets: bool,
        refs: Sequence[str],
        asked_page: Callable[[str], bool],
    ) -> ScriptRun:
        """Run ``script`` in the page of the thread's current tab and wait at most ``timeout_s`` for its value (item
        263), with the elements of ``refs`` as its arguments when they are given (item 738). What the script led to
        is waited for as after a step (a tab it opened, a dialog), and the page is settled
        after every script as after a step (item 270), so that a navigation it started is let load, also one that
        commits after its value came back; the address rules then hold as after a step: a tab that ended on an address
        they forbid is reset to a blank page and the call fails. After a script still running when the wait ended, only
        a navigation under way is let commit: the page cannot tell its DOM is quiet while the script holds it. With
        ``hide_secrets`` (every mode but yolo, item 533) it is refused on a page that holds a password, one-time-code or
        card field, which a script reads whole, an autofilled value too, and what it gives back shows the cookies of the
        site as ``[hidden]``. It is refused, and nothing runs, when ``asked_page`` says no to the address the tab is on
        as the script is about to start: the call was judged for another page (item 3711); and where it could get at a
        login Dot typed into a tab of the chat (:meth:`_keep_off_logins`). What it gets into takes no login from then on
        (:attr:`ThreadTabs.scripted`)."""

        async def let_in(thread: ThreadTabs, tab: Tab, origin: SameOrigin | None) -> None:
            await self._keep_off_logins(thread, tab, origin)
            _require_asked_page(tab.page.url, asked_page)
            for ran in (thread.scripted, thread.ever_scripted):
                ran |= {origin, _origin_shown(tab)}  # the page around a frame counts with it

        return await self._run_script(thread_id, script, timeout_s, hide_secrets, refs, let_in)

    async def press_again(self, thread_id: str, ref: str, hide_secrets: bool) -> ScriptRun:
        """Send the element ``ref`` the pointer sequence of a click with a script of Dot's own (item 781), for a click
        that did nothing. It leaves nothing in the page, so it is no script of the run: a login goes into the page after
        it as before (item 4459)."""

        async def let_in(thread: ThreadTabs, tab: Tab, origin: SameOrigin | None) -> None:
            """Wherever it runs: nothing of it stays."""

        return await self._run_script(thread_id, _PRESS_SCRIPT, _PRESS_S, hide_secrets, (ref,), let_in)

    async def _keep_off_logins(self, thread: ThreadTabs, tab: Tab, origin: SameOrigin | None) -> None:
        """Raise when a script of the run in ``tab``, in a document of ``origin``, could get at a login Dot typed into a
        tab of the chat (item 4459): in a page that may hold it, now or as that tab goes on, or in what the tab keeps
        for the origin. A tab with no tie to ``tab`` counts by the origin it shows, whose tabs may tell one another."""
        tied: list[Tab] = _tied(thread, tab)
        # A copy: a tab that closes itself while another is looked at would have the next one passed over.
        for number, one in enumerate(list(thread.tabs), start=1):
            if one.holds_login and (one in tied or (origin is not None and _origin_shown(one) == origin)):
                raise _login_shown(one, number)
            if one in tied and origin in one.kept_in:
                raise BrowserError(_LOGIN_KEPT.format(tab=number), {"url": one.page.url, "tab": number})
            if one in tied and any(held.covers == origin for held in one.filled_values):
                await self._past_login(one, number)

    async def _past_login(self, tab: Tab, number: int) -> None:
        """Look once more, before the first script of the run is let onto an origin that a login typed into ``tab`` was
        given to, whether the tab holds a copy there (item 4459): a page may write one as it is left. Raise when it
        does. What Dot does by the values ends with it, but where scripts stay off (:attr:`Tab.kept_in`): by which
        fields are marked, a script would find a weak password."""
        page: Page = tab.page
        copies: list[bool] = [
            _has_copy(await stored_in(frame), values)
            for frame in page.frames
            if (values := _given(tab, document_of(frame)))
        ]
        if any(copies) or await shows_filled(page, tab.filled_values):
            raise BrowserError(_LOGIN_KEPT.format(tab=number), {"url": page.url, "tab": number})
        tab.filled_values = {one for one in tab.filled_values if one.covers in tab.kept_in}

    async def _require_page_for_script(self, tab: Tab, number: int, hide_secrets: bool) -> None:
        """Raise, before anything is put into the page ``tab`` shows, when it may hold a login (item 4459) or, with
        ``hide_secrets``, has a field for a secret (item 533)."""
        if tab.holds_login:
            raise _login_shown(tab, number)
        if hide_secrets and await holds_secret_field(tab.page):
            raise BrowserError(
                "a script stays off a page that holds a password, one-time-code or card field: it could read what "
                "the field holds, a value Chrome filled in too. Use the other browser tools, which hide such "
                "values, or ask the user to take over the browser",
                {"url": tab.page.url},
            )

    async def _run_script(
        self,
        thread_id: str,
        script: str,
        timeout_s: float,
        hide_secrets: bool,
        refs: Sequence[str],
        let_in: Callable[[ThreadTabs, Tab, SameOrigin | None], Awaitable[None]],
    ) -> ScriptRun:
        """:meth:`run_script_on`, with ``let_in`` asked last before the script whether it runs in the document the tab
        shows; the script runs in no other."""
        async with self._scripting(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            # No script runs in a page on a URL the rules forbid (item 554): it would read the page, and act in it.
            await self._enforce_landing(tab)
            await self._require_page_for_script(tab, thread.active + 1, hide_secrets)
            await self._guard_payments(thread)
            stopped_before: int = self._stopped_in(thread)
            address: str = tab.page.url
            # What the page sends while the script runs and the page settles (item 741): the run's record and the
            # value say where a script may have sent something; nothing is held back for it.
            sent: Counter[str] = Counter()

            def seen(request: Request) -> None:
                if request.method.upper() not in READ_METHODS:
                    parts = urlsplit(request.url)
                    sent[f"{request.method.upper()} {parts.hostname or ''}{parts.path}"[:_SENT_CHARS]] += 1

            if hide_secrets:
                # The cookies of the page the script runs in: held before it runs as well as after, so that one it
                # deletes or overwrites is hidden too, and for the rest of the chat (item 533).
                self._cookie_values.setdefault(thread_id, set()).update(await cookie_secrets(tab.page, address))

            async def starting(origin: SameOrigin | None) -> None:
                await let_in(thread, tab, origin)
                self._still_ours()

            tab.page.on("request", seen)
            try:
                before: _Watch = self._watch(thread, tab)
                started: float = time.monotonic()
                end, text, cut = await run_script(tab.page, script, timeout_s, refs, starting)
                if hide_secrets:
                    self._cookie_values.setdefault(thread_id, set()).update(await cookie_secrets(tab.page, address))
                seconds: float = time.monotonic() - started
                current: Tab
                opening: bool
                unsettled: str | None = None
                if end == "timeout":
                    # The script holds the page still: it takes no turn, and the tabs it opened are what can land.
                    opening = await self._let_births_land(tab)
                    current = await self._current_tab(thread)
                    await self._let_commit(current)
                else:
                    opening = await self._let_events_land(tab)
                    current = await self._current_tab(thread)
                    unsettled = await self._settle_acted(current)
                # Both are said when both happened: the run must know that what it did went through (the review).
                looked: str | None = describe_surprise(before, self._watch(thread, tab))
                surprise: str | None = "; ".join(said for said in (looked, unsettled) if said) or None
                await self._enforce_landing(current)
            except DotError as error:
                # What the script led the tab to may be an address that carries a cookie: the refusal names it.
                self.mask_held(thread_id, error)
                raise
            finally:
                tab.page.remove_listener("request", seen)
            told: str | None = _TAB_OPENING if surprise is None and opening else surprise
            masked: Held = self._held(thread_id)
            lines: tuple[str, ...] = tuple(
                self.held_back(thread_id, line if count == 1 else f"{line} (×{count})", held=masked)
                for line, count in sent.most_common(_SENT_LINES)
            )
            if sent:
                _log.info(
                    "browser_script_sent",
                    requests=sum(sent.values()),
                    hosts=", ".join(sorted({line.split(" ", 1)[1].split("/", 1)[0] for line in sent})),
                )
            return ScriptRun(
                end=end,
                text=self.held_back_cut(thread_id, text, SCRIPT_VALUE_CHARS, held=masked)
                if cut
                else self.held_back(thread_id, text, held=masked),
                cut=cut,
                url=self.held_back(thread_id, current.page.url, held=masked),
                surprise=None if told is None else self.held_back(thread_id, told, held=masked),
                seconds=seconds,
                sent=lines,
                stopped_presses=self._stopped_in(thread) - stopped_before,
            )

    async def back(self, thread_id: str, hide_secrets: bool) -> PageView:
        async with self._acting(thread_id, opens=False) as thread:
            tab: Tab = await self._current_tab(thread)
            step: BackStep = await go_back(tab.page, _ms(self._config.navigation_timeout_s))
            if step.moved == "frame":
                # The page itself stayed, status and all; the run is told what the step moved (item 4141).
                add_note(tab, "went back in a frame in the page; the page itself stayed where it was")
            elif step.moved == "stayed":
                add_note(
                    tab,
                    f"the page stayed where it was ({step.why or 'nothing moved'}); the step back was "
                    "not taken, so going back again tries the same earlier page",
                )
            else:
                tab.status = step.status
            # The step went through: a page that does not settle after it is said, not failed, as a run told only
            # that the call failed went back a second time (item 4141).
            unsettled: str | None = await self._settle_acted(tab)
            try:
                await self._enforce_landing(tab)
                capture: _Capture = await self._capture_loaded(tab, hide_secrets)
                view: PageView = await self._assemble(thread, tab, capture, capture.rendered, "full")
            except ForbiddenUrlError:
                raise
            except BrowserError as error:
                # So is a page that cannot be read (item 4222). A connection that broke is no such: its tab is gone.
                raise BrowserError(
                    f"{'the page stayed where it was' if step.moved == 'stayed' else 'went back one step'}, but "
                    f"reading the page failed: {error.message}; "
                    + (
                        "read the page again" if step.moved == "stayed" else "do not go back again, read the page again"
                    ),
                    error.context,
                ) from error
            return view if unsettled is None else view.model_copy(update={"notes": (*view.notes, unsettled)})

    async def switch_tab(self, thread_id: str, index: int, hide_secrets: bool) -> PageView:
        async with self._acting(thread_id, opens=False) as thread:
            self._require_tab_index(thread_id, thread, index)
            thread.active = index - 1
            tab: Tab = thread.tabs[thread.active]
            # The tab is made the window's visible one only when the window may be raised (item 97).
            if self._config.raise_window:
                await bring_to_front(tab.page)
            return await self._full_view(thread, tab, hide_secrets)

    async def close_tab(self, thread_id: str, index: int | None, hide_secrets: bool) -> PageView:
        """Close the chat's tab ``index``, or every tab of the chat but its current one when ``index`` is ``None``
        (item 696), and show the tab that is current then. Only the chat's own tabs are counted and closed."""
        async with self._acting(thread_id, opens=False) as thread:
            if index is None:
                current: Tab = await self._current_tab(thread)
                for other in [tab for tab in thread.tabs if tab is not current]:
                    await self._close_tab_object(thread, other)
            else:
                self._require_tab_index(thread_id, thread, index)
                await self._close_tab_object(thread, thread.tabs[index - 1])
            tab: Tab = await self._current_tab(thread)
            return await self._full_view(thread, tab, hide_secrets)

    def _require_tab_index(self, thread_id: str, thread: ThreadTabs, index: int) -> None:
        """Refuse a tab number the chat has no tab for, naming the tabs it has and those that closed (item 1209)."""
        if 1 <= index <= len(thread.tabs):
            return
        error: BrowserError = BrowserError(missing_tab(index, thread), {"index": index, "open_tabs": len(thread.tabs)})
        self.mask_held(thread_id, error)
        raise error

    async def upload(self, thread_id: str, ref: str, paths: Sequence[str], hide_secrets: bool) -> PageView:
        """Give ``paths`` to the file field of the upload control ``ref``, or to the file chooser a click on it opens
        (:func:`upload_files`). A control the page drew anew since the view that showed ``ref`` (a composer redraws its
        toolbar, also while the step waits for its yes) is the one alike control the page shows now
        (:meth:`_redrawn`, item 1199)."""
        async with self._acting(thread_id, opens=False) as thread:
            tab: Tab = await self._current_tab(thread)
            await self._enforce_landing(tab)
            given: str = ref
            tab.expect_chooser = True
            try:
                try:
                    late: bool = await upload_files(tab.page, ref, list(paths), _ms(self._config.action_timeout_s))
                except RefGoneError:
                    again: str | None = await self._redrawn(tab, ref, hide_secrets)
                    if again is None:
                        raise
                    late = await upload_files(tab.page, again, list(paths), _ms(self._config.action_timeout_s))
                    given = again
                    add_note(tab, f"the page drew the control {ref} anew since it was read: the files went to {again}")
            finally:
                tab.expect_chooser = False
            done: str = f"the upload went through: {len(paths)} file(s) given to {given}"
            if late:  # the page may be at work on them, or not hold them yet (item 4442)
                done = f"{len(paths)} file(s) given to {given}; the page did not answer in time: see if it shows them"
                add_note(tab, done)
            try:
                unsettled: str | None = await self._settle_acted(tab)
                view: PageView = await _read_after(self._changes_view(thread, tab, hide_secrets), done)
            except DotError as error:
                # The page holds the files: an error from here on says so, and their copies are kept (item 3705).
                error.context = {**error.context, FILES_GIVEN: len(paths)}
                raise
            return view if unsettled is None else view.model_copy(update={"notes": (*view.notes, unsettled)})

    async def _redrawn(self, tab: Tab, ref: str, hide_secrets: bool) -> str | None:
        """The ref the control ``ref`` of the tab's last view has on the page now (:func:`redrawn_ref`), from a new
        snapshot of the whole page, which becomes the tab's lines. ``None`` while the page is at another address than
        that view's, and when that view or the new snapshot was of a part of the page only: one alike control in a part
        may be one of several on the page."""
        if tab.rendered_partial or tab.page.url != tab.rendered_url:
            return None
        shown: tuple[SnapshotLine, ...] = tab.lines
        capture: _Capture = await self._capture(tab, hide_secrets)
        tab.lines = capture.lines
        found: str | None = None if capture.partial else redrawn_ref(shown, capture.lines, ref)
        _log.info("browser_ref_redrawn", ref=ref, found=found, url=tab.page.url)
        return found

    async def document_addresses(self, thread_id: str, refs: Sequence[str]) -> dict[str, str | None]:
        """The address of the document each of ``refs`` stands in, read as an approval card is made (item 4292);
        ``None`` for one that cannot be read, which its step is then not sent for."""
        async with self._locked(thread_id) as thread:
            if not thread.tabs:
                return dict.fromkeys(refs)
            page: Page = thread.tabs[thread.active].page
            return {ref: await document_address(page, ref, _CARD_ADDRESS_MS) for ref in refs}

    async def under_press(self, thread_id: str, where: str | tuple[float, float]) -> UnderPress | None:
        """What a press of the ref or at the pixel ``where`` lands on in a frame the chat's last view left out
        (:func:`dotagent.browser.under_press.under_press`, item 4284)."""
        async with self._locked(thread_id) as thread:
            tab: Tab = await self._current_tab(thread)
            return await self._read_held(tab, lambda: under_press(tab.page, where))

    # ------------------------------------------------------------------ reads without browser access

    def peek_line(self, thread_id: str, ref: str) -> str | None:
        """The snapshot line of ``ref`` in the thread's current tab, for judging a step before it runs."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or not thread.tabs:
            return None
        return line_for_ref(thread.tabs[thread.active].lines, ref)

    def peek_lines(self, thread_id: str) -> tuple[SnapshotLine, ...] | None:
        """The snapshot lines of the thread's current tab as its last view read them; ``None`` when the thread has no
        tab."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or not thread.tabs:
            return None
        return thread.tabs[thread.active].lines

    def peek_at(self, thread_id: str, x: float, y: float) -> tuple[str, ...]:
        """The refs of the elements at the viewport pixel (``x``, ``y``) in the thread's current tab, as its last
        snapshot drew them (:func:`dotagent.browser.snapshot.refs_at_point`), for judging a click at a pixel before it
        runs."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or not thread.tabs:
            return ()
        return refs_at_point(thread.tabs[thread.active].lines, x, y)

    def peek_bare_frame(self, thread_id: str, x: float, y: float) -> bool:
        """Whether the viewport pixel (``x``, ``y``) stands in a frame the last snapshot of the thread's current tab
        shows nothing of (:func:`dotagent.browser.snapshot.bare_frame_at`, item 4284)."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        return bool(thread and thread.tabs and bare_frame_at(thread.tabs[thread.active].lines, x, y))

    def peek_near(self, thread_id: str, ref: str) -> tuple[str, ...]:
        """The snapshot lines of the buttons near the field ``ref`` in the thread's current tab, which Enter in it may
        press (:func:`dotagent.browser.snapshot.controls_near`), for judging a step before it runs (item 682)."""
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or not thread.tabs:
            return ()
        return controls_near(thread.tabs[thread.active].lines, ref)

    def current_url(self, thread_id: str) -> str | None:
        thread: ThreadTabs | None = self._threads.get(thread_id)
        if thread is None or not thread.tabs:
            return None
        return thread.tabs[thread.active].page.url
