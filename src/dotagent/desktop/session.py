"""The desktop session: the single owner of everything that touches the screen.

Every accessibility, CGEvent and Cocoa call runs on one worker thread, one operation at a time. The session remembers,
per conversation thread, which application the thread works in, the elements it was given refs for and what it was shown
of each view. A ref therefore means the same element for as long as the element lives, and a repeated look at a view
shows only what changed.
"""

import asyncio
import contextlib
import subprocess
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Literal

from pydantic import JsonValue

from dotagent.config import DesktopConfig
from dotagent.core.errors import (
    ApprovalNoted,
    ApprovalParked,
    ApprovalRejected,
    DesktopError,
    DesktopPermissionError,
    DesktopStepNotSent,
    FailSafeTriggered,
    HandedOff,
    OwnerAtTheMac,
    PolicyDenied,
    RunCancelled,
    ValueNotKept,
)
from dotagent.core.logs import get_logger
from dotagent.core.noted import noted_in_batch_text
from dotagent.core.outcomes import Dispatch, OutcomeCheck, SightEnd, already_shown, holds_back, judge_sight
from dotagent.core.text import fold_search
from dotagent.core.types import FrozenModel
from dotagent.desktop import actions, apps, ax, memory, ocr, perms, safety, screen, shots, views
from dotagent.desktop import input as hid
from dotagent.desktop.actions import Effect, Inspection, SecureFieldCheck, StepEnv
from dotagent.desktop.call_stop import WorkerStop, set_call_stop
from dotagent.desktop.cua import DriverRefused, DriverStart, NoDriver, RunningDriver
from dotagent.desktop.memory import AppMemory, ThreadDesktop
from dotagent.desktop.pointer import PointerOverlay, label_of
from dotagent.desktop.presence import WAITS_FOR_AWAY, OwnerPresence, owner_back_note, owner_here_note
from dotagent.desktop.remote_hold import DesktopInputPaused, RemoteHold
from dotagent.desktop.render import describe_step
from dotagent.desktop.safety import StepContext
from dotagent.desktop.types import (
    ActOutcome,
    AppInfo,
    AppView,
    AXElement,
    Node,
    OpenedApp,
    Point,
    Rect,
    ScreenshotView,
    Snapshot,
    SnapshotView,
    Step,
    StepReport,
    TextRead,
    WindowInfo,
    parse_ref,
)
from dotagent.desktop.views import ViewRequest
from dotagent.vault import shown

_log = get_logger("dotagent.desktop.session")

_THREAD_CAP: int = 32
# How long a step's review may take before its answer is taken to have come from the owner, who may have moved the
# pointer to give it (:meth:`DesktopSession._run_step`).
_ANSWERED_AT_ONCE_S: float = 1.0
_WAKE_THRESHOLD: int = 8
_WAKE_WAIT_S: float = 4.0
_WAKE_POLL_S: float = 0.15
_STEP_GAP_S: float = 0.06
# How long the applications the preview of a batch listed stand for its act (item 343): the act follows at once unless
# the owner was asked about the batch, which takes longer.
_LISTING_KEPT_S: float = 1.0
_WINDOW_WAIT_S: float = 3.0
# An application that was only just started: 7 of 20 of macOS's own had no window yet after 3 s on a slow Mac (item
# 4315), and a run told so opened a second one.
_FIRST_WINDOW_WAIT_S: float = 10.0
# How long an application that may live in the menu bar alone is given to show a window before its signs are enough.
_SIGNS_ENOUGH_S: float = 2.0
# What waiting for the window of an application came to, and what is said when there is nothing to show of it.
type _FirstWindow = Literal["readable", "unreadable", "none"]
_NO_VIEW: Mapping[_FirstWindow, str] = {
    "unreadable": (
        "its window is on the screen and could not be read yet: look again with desktop_snapshot, and with "
        "desktop_screenshot if that fails too"
    ),
    "none": (
        "it is running and has no window: look again with desktop_snapshot first, since a slow one may show it now; "
        "then desktop_act with the key cmd+n or the menu File > New, or its menu bar with scope menu_bar"
    ),
}
_WINDOW_POLL_S: float = 0.1
_AWAKE_MARGIN_S: float = 120.0
_DISPLAY_WAKE_S: float = 0.6
_IDLE_HOLD_S: int = 5
_REAP_TIMEOUT_S: float = 2.0
_CAFFEINATE: str = "/usr/bin/caffeinate"
_FRONT_ACTIONS: frozenset[str] = frozenset({"click", "double_click", "right_click", "type", "paste", "key", "drag"})
# How often a run that waits for its turn at the desktop looks whether the run that holds it waits for the owner, and
# how long that wait has lasted before it counts as one (a policy check answers in milliseconds), item 555.
_TURN_POLL_S: float = 0.5
# How often a batch that waits for the owner to step away looks again (item 1890).
_AWAY_POLL_S: float = 0.5
_ASKING_GRACE_S: float = 2.0
# How long a step waits for the words it was expected to show (item 1146), how often the window is read meanwhile, and
# how long the steps of one batch may wait together, so that the waits cannot carry a batch past its tool's time.
_EXPECT_WAIT_S: float = 5.0
_EXPECT_POLL_S: float = 0.25
_EXPECT_BATCH_S: float = 10.0
_EXPECTED_TEXT: str = "the window shows the expected text"
# The longest the look after a batch (the wait for the window to settle and the read of it) may take: past it the
# result says what the steps did and that the window was not read, instead of holding the run (item 2220).
CLOSING_DEADLINE_S: float = 20.0
_LOOK_AGAIN: str = "look again with desktop_snapshot"
# What an accessibility call that failed says when the step it was for did not go out (:data:`ax._ACT_RETRY`).
_NOTHING_DONE: str = "nothing was done"
_VALUE_NOT_KEPT: OutcomeCheck = OutcomeCheck(
    condition="the field holds the value set",
    status="contradicted",
    evidence="it reads something else after the step",
    reason="the field did not keep the value: click it and use type or paste instead",
)


class StepReview(FrozenModel):
    """One step about to run, as the reviewer sees it: what it is, the application it happens in and what it touches."""

    index: int
    step: Step
    description: str
    context: StepContext
    target: str


type StepReviewer = Callable[[StepReview], Awaitable[None]]
"""Called before each step of a batch; raises ``PolicyDenied``, ``ApprovalRejected`` or ``HandedOff`` to stop it."""


@dataclass(frozen=True, slots=True)
class _Hold:
    """A ``caffeinate`` child that keeps the Mac and its display awake until ``expires_at`` (monotonic seconds)."""

    process: subprocess.Popen[bytes]
    expires_at: float


@dataclass(frozen=True, slots=True)
class _Look:
    """A look at ``app`` under way, and when it began."""

    app: AppInfo
    began: float


@dataclass(frozen=True, slots=True)
class _Walk:
    snapshot: Snapshot
    windows: tuple[WindowInfo, ...]
    scale: float


@dataclass(frozen=True, slots=True)
class _Batch:
    """What a run of steps left behind: the reports, why it stopped, the environment and the thread's memory."""

    reports: tuple[StepReport, ...]
    stopped: str | None
    env: StepEnv
    state: ThreadDesktop
    side_effects: bool
    # The step that waits for the owner to step away, with the steps after it (item 1890); None when none does.
    waits_from: int | None
    came_back: bool


def _log_queued_failure(done: Future[None]) -> None:
    """Log what a job queued on the worker thread with nothing waiting for it raised (:meth:`DesktopSession._queue`)."""
    if not done.cancelled() and (error := done.exception()) is not None:
        _log.warning("desktop_queued_job_failed", error=str(error), kind=type(error).__name__)


# The window after a batch, the note of why there is none, and the thread's memory after the look.
type _Closing = tuple[SnapshotView | None, str | None, ThreadDesktop]


def closing_timeout_note(seconds: float) -> str:
    """Why a batch's result has no window (item 2220): the look after the steps ran out of time."""
    return (
        f"the steps above went as they say, but the window did not settle and could not be read within {seconds:.0f} "
        "s; take a desktop_snapshot (or a desktop_screenshot) to see what they did before going on"
    )


def _window_view(max_chars: int) -> ViewRequest:
    """The view shown after an application opens or a batch ends: its window, the changes since the last view."""
    return ViewRequest(scope="window", ref=None, query=None, full=False, max_chars=max_chars)


def no_browser_chrome() -> frozenset[int]:
    """The Chromes Dot's browser works in, for a desktop session with no browser beside it (``dotx desktop``): none."""
    return frozenset()


def _pick_app(state: ThreadDesktop, name: str | None, running: Sequence[AppInfo], preferred: frozenset[int]) -> AppInfo:
    """The application a call is about: the one named, else the one the thread works in, else the one in front. A name
    that fits several applications means the one this thread works in, else the ``preferred`` one, the Chrome Dot's
    browser works in, else the one in front (item 750)."""
    if name is not None:
        return apps.require_app(name, running, preferred, state.pid)
    if state.pid is not None:
        for app in running:
            if app.pid == state.pid:
                return app
        raise DesktopError(
            f"the application this conversation was working with (pid {state.pid}) is not running any more; "
            "name the application with app",
            {"pid": state.pid},
        )
    front: AppInfo | None = next((app for app in running if app.frontmost), None)
    if front is None:
        raise DesktopError("no application has the keyboard focus right now; name the application with app", {})
    return front


def _refuse_secrets(app: AppInfo) -> None:
    if safety.is_secrets_app(app.name, app.bundle_id):
        raise DesktopError(
            f"{app.name} holds passwords or keys; its content is never read and it is never controlled",
            {"app": app.name, "bundle_id": app.bundle_id or ""},
        )


_OWN_WINDOW_SHOWN: str = (
    "Dot's own window may show a secret of the owner's vault right now, and the accessibility tree of a window gives "
    "the text of what it shows: it is not read while the secret may be on the screen, as a password manager is never "
    "read. Try again in a minute"
)


def _notes_of(snapshot: Snapshot) -> tuple[str, ...]:
    return tuple(
        f"{count} element{'s' if count != 1 else ''} could not be read: {ax.error_text(code)}"
        for code, count in sorted(snapshot.skipped.items())
    )


def _root_of(memory_of_app: AppMemory, request: ViewRequest, app: AppInfo) -> AXElement | None:
    """The element a subtree view starts from, or ``None`` for a view of windows or the menu bar."""
    if request.ref is None:
        return None
    element: AXElement | None = memory.known_elements(memory_of_app).get(request.ref)
    if element is None:
        raise DesktopError(
            f"a{request.ref} is not an element of {app.name} that this conversation has been shown; "
            "take a new snapshot first",
            {"ref": f"a{request.ref}", "app": app.name},
        )
    return element


def _windowless(nodes: Sequence[Node]) -> bool:
    """Whether a view shows an application that has no window (item 4315): the Dock's list or signs in the menu bar are
    all there is of it, so there is nothing to wake and no window to capture."""
    tops: set[str] = {node.role for node in nodes if node.indent == 0}
    return bool(tops) and tops <= {"AXList", "AXMenuBar"}


def _readable_job(config: DesktopConfig, pid: int) -> bool:
    return ax.can_be_read(ax.app_element(pid, config.ax_timeout_s), pid)


def _walk_job(
    config: DesktopConfig,
    pid: int,
    request: ViewRequest,
    root: AXElement | None,
    known: Snapshot | None,
    first_ref: int,
) -> _Walk:
    """Walk the accessibility tree of an application and list the windows (worker thread)."""
    element: AXElement = ax.app_element(pid, config.ax_timeout_s)
    roots: tuple[ax.Root, ...] = (
        (ax.Root(root, None),) if root is not None else ax.roots_for(element, pid, request.scope)
    )
    limits: ax.WalkLimits = ax.WalkLimits(config.ax_max_nodes, config.ax_max_depth, config.ax_budget_s)
    snapshot: Snapshot = ax.snapshot(known, roots, pid, first_ref, limits)
    return _Walk(
        snapshot=snapshot,
        windows=screen.windows_everywhere(),
        scale=screen.model_scale(screen.main_display().bounds, config.screenshot_max_edge),
    )


def _list_job(config: DesktopConfig) -> tuple[AppView, ...]:
    running: tuple[AppInfo, ...] = apps.list_apps()
    scale: float = screen.model_scale(screen.main_display().bounds, config.screenshot_max_edge)
    return views.app_views(running, screen.windows_everywhere(), scale)


def _app_view_job(config: DesktopConfig, app: AppInfo) -> AppView:
    scale: float = screen.model_scale(screen.main_display().bounds, config.screenshot_max_edge)
    return views.app_view(app, screen.windows_everywhere(), scale)


def _open_job(
    config: DesktopConfig, query: str, preferred: frozenset[int], bundle: str | None, current: int | None
) -> tuple[AppInfo, bool]:
    """Open an application (worker thread): the application and whether this call started it. An application that
    runs without a window is asked to reopen one, as a click on its Dock icon would. ``bundle``, the path a check of
    ``query`` came to, is what starts when none runs (item 418)."""
    listed: tuple[AppInfo, ...] = apps.list_apps()
    running: AppInfo | None = apps.find_app(query, listed, preferred, current)
    if running is None:
        return apps.open_app(query, config.launch_timeout_s, preferred, bundle, current), True
    # Launch Services reopens a window for a bundle id, whichever copy of it it picks: not while another copy runs.
    twins: bool = any(app.pid != running.pid and app.bundle_id == running.bundle_id for app in listed)
    if not twins and not views.has_window(running.pid, screen.windows_everywhere()):
        apps.launch(running.bundle_id or running.bundle_path or running.name)
    apps.activate(running, config.activate_timeout_s)
    return running, False


def _context_of(app: AppInfo, node: Node | None, lines: Mapping[str, str]) -> StepContext:
    role: safety.AppRole = safety.app_role(app.name, app.bundle_id)
    return StepContext(
        role=role,
        app=app.name,
        element=None if node is None else safety.judged_element(node.role, node.label, node.value),
        secure=node is not None and node.secure(),
        line=lines.get(app.name) if role == "terminal" else None,
    )


def _node_for(known: Mapping[int, Node], raw_ref: str | None) -> Node | None:
    if raw_ref is None:
        return None
    try:
        number: int = parse_ref(raw_ref)
    except ValueError as error:
        raise DesktopError(str(error), {"ref": raw_ref}) from error
    return known.get(number)


def _preview_job(
    state: ThreadDesktop,
    name: str | None,
    steps: Sequence[Step],
    lines: Mapping[str, str],
    running: tuple[AppInfo, ...],
    preferred: frozenset[int],
) -> tuple[StepContext, ...]:
    """The context of each step as far as it can be told without touching the screen (worker thread), each with the
    terminal lines the steps before it typed."""
    current: AppInfo = _pick_app(state, name, running, preferred)
    known: Mapping[int, Node] = memory.known_nodes(memory.memory_of(state, current.pid))
    contexts: list[StepContext] = []
    typed: Mapping[str, str] = lines
    for step in steps:
        if step.action == "activate":
            named: AppInfo | None = apps.find_app(step.text or "", running, preferred, current.pid)
            if named is not None:
                current = named
                known = memory.known_nodes(memory.memory_of(state, current.pid))
            context: StepContext = _context_of(current, None, typed)
        else:
            context = _context_of(current, _node_for(known, step.ref), typed)
        contexts.append(context)
        typed = safety.lines_after(typed, step, context)
    return tuple(contexts)


def _needs_front(steps: Sequence[Step], known: Mapping[int, Node]) -> bool:
    """Whether the steps, up to the first one that chooses the application, need the target in front. A click that
    is a press through accessibility (item 862) needs it no more than a press does; ``known`` holds the elements the
    last view showed."""
    for step in steps:
        if step.action == "activate":
            return False
        if step.action in _FRONT_ACTIONS:
            node: Node | None = _node_for(known, step.ref) if step.action == "click" else None
            if node is not None and actions.pressed_on_click(step, node.role, node.enabled):
                continue
            return True
    return False


def _look_from_now(app: AppInfo) -> _Look:
    """The start of a look at ``app``, or of a step in it, on the worker thread. Refused while a secret of the owner's
    vault may be on the screen (items 621 and 3772, :mod:`dotagent.vault.shown`) and ``app`` is one of Dot's own: the
    eye of Settings › Access › Passwords, or a form that takes a secret, shows it in the window's text, which the
    accessibility tree gives whole. As a password manager's content is never read (:func:`_refuse_secrets`), the window
    of Dot is not."""
    look: _Look = _Look(app=app, began=time.monotonic())
    if shown.on_screen() and safety.shows_own_window(app.name, app.bundle_id):
        raise DesktopError(_OWN_WINDOW_SHOWN, {"app": app.name})
    return look


def _refuse_shown_since(look: _Look) -> None:
    """Give nothing of what was read since ``look`` began when a secret may have been on the screen at any moment of it
    and ``app`` is one of Dot's own, on the worker thread."""
    if shown.on_screen_since(look.began) and safety.shows_own_window(look.app.name, look.app.bundle_id):
        raise DesktopError(_OWN_WINDOW_SHOWN, {"app": look.app.name})


def _shows_job(config: DesktopConfig, pid: int, text: str) -> bool:
    """Whether an element of the application's front window shows ``text`` in its name or its value (worker thread):
    what a step that expects to see it is asked (item 1146). A secure field is never one: what it holds is not read.
    The walk is one of its own, so the refs and the views the thread was shown stay as they are."""
    element: AXElement = ax.app_element(pid, config.ax_timeout_s)
    limits: ax.WalkLimits = ax.WalkLimits(config.ax_max_nodes, config.ax_max_depth, config.ax_budget_s)
    walked: Snapshot = ax.snapshot(None, ax.roots_for(element, pid, "window"), pid, 1, limits)
    wanted: str = fold_search(text)
    return any(
        not node.secure() and (wanted in fold_search(node.label) or wanted in fold_search(node.value))
        for node in walked.nodes
    )


def _dispatch_of(error: DesktopError) -> Dispatch:
    """Whether a step that failed with ``error`` went out: one refused before any input was sent, or whose
    accessibility call says nothing was done, did not; any other may have."""
    retry: object = error.context.get("retry")
    if isinstance(error, DesktopStepNotSent) or (isinstance(retry, str) and retry.startswith(_NOTHING_DONE)):
        return "not_sent"
    return "unknown"


def _seconds_of(step: Step) -> float:
    if step.seconds is None:
        raise DesktopError("a wait step has no seconds", {})
    return step.seconds


def _remeasure(env: StepEnv) -> StepEnv:
    """Note which application holds the keyboard now; the next keyboard step must find it still there."""
    front: int | None = apps.frontmost_pid()
    running: tuple[AppInfo, ...] = env.running
    if front is not None and all(app.pid != front for app in running):
        running = apps.list_apps()
    return replace(env, expected_front=front, running=running)


def _front_taken_by(before: StepEnv, after: StepEnv) -> str | None:
    """The name of the application that came to the front during a step, when it is neither the one that was in front
    nor the one the batch works in (which a click may well bring forward); ``None`` when the front did not change or
    cannot be told. An unknown front before the step is no change to speak of: nothing is known to have been taken."""
    front: int | None = after.expected_front
    if front is None or before.expected_front is None or front in (before.expected_front, after.app.pid):
        return None
    taker: AppInfo | None = next((app for app in after.running if app.pid == front), None)
    return "another application" if taker is None else taker.name


def _switch_job(config: DesktopConfig, env: StepEnv, state: ThreadDesktop, app: AppInfo) -> StepEnv:
    """The environment for the steps that follow an ``activate`` step (worker thread)."""
    return replace(
        env,
        app=app,
        app_element=ax.app_element(app.pid, config.ax_timeout_s),
        elements=memory.known_elements(memory.memory_of(state, app.pid)),
        running=apps.list_apps(),
        expected_front=apps.frontmost_pid(),
        expected_pointer=None,
    )


def _sent_unmeasured(index: int, step: Step, effect: Effect, error: DesktopError) -> StepReport:
    """The report of step ``index``, which went out, when what came after it could not be read (``error``): done and
    sent, with the checks it made of itself and one uncertain check that says what was not read."""
    unread: OutcomeCheck = OutcomeCheck(
        condition="the application in front after the step",
        status="uncertain",
        evidence=f"reading it failed: {error.message}",
        reason="look at the screen before going on, and do not send the step again",
    )
    return StepReport(
        index=index,
        description=describe_step(step),
        outcome="done",
        detail=effect.detail,
        dispatched="sent",
        checks=(*effect.checks, unread),
    )


def _unmeasured_stop(index: int, error: DesktopError) -> str:
    """Why a batch stops after step ``index``, which went out, when the application in front could not be read after
    it (``error`` says why): the next keys' target is not known."""
    return (
        f"step {index} was sent, and the application in front could not be read after it ({error.message}): do not "
        "send it again; look at the screen before going on"
    )


@dataclass(slots=True)
class _Front:
    before: int | None
    epoch: int
    left: int | None = None


def _front_or_none() -> int | None:
    """The application in front, or ``None`` when that cannot be told (worker thread)."""
    try:
        return apps.frontmost_pid()
    except DesktopError:
        return None


# The steps whose pointer ripples where it lands (item 706).
_CLICKS: frozenset[str] = frozenset({"click", "double_click", "right_click"})
# The steps Dot's pointer ripples for where it lands: a click, and a press through accessibility (item 869).
_RIPPLES: frozenset[str] = _CLICKS | {"press"}
# Who the pointer's label says does a step when no agent of the owner's does (item 869).
DOT_NAME: str = "Dot"

type _CaughtStepError = PolicyDenied | ApprovalRejected | HandedOff | DesktopError
type _EnvCall = Callable[[Callable[[], StepEnv]], Awaitable[StepEnv]]


@dataclass(frozen=True, slots=True)
class _StepStop:
    """What a step that stops a batch leaves behind: its report and why the batch stops."""

    report: StepReport
    stopped: str
    waits_from: int | None = None
    came_back: bool = False


def _step_report(
    index: int,
    step: Step,
    outcome: Literal["done", "failed", "skipped"],
    detail: str,
    sent: Dispatch,
    checks: tuple[OutcomeCheck, ...] = (),
) -> StepReport:
    return StepReport(
        index=index,
        description=describe_step(step),
        outcome=outcome,
        detail=detail,
        dispatched=sent,
        checks=checks,
    )


def _unverified_stop(unverified: int | None, index: int, step: Step) -> str | None:
    """Why step ``index`` is held back when an earlier step's field check is not verified (item 1149)."""
    if unverified is None or not step.acts_on_what_was_left():
        return None
    return (
        f"step {unverified}'s field is not verified to hold what was written, so step {index}, which acts "
        "on it, was not sent: the field's line in the window below shows what it holds; if that is what "
        f"you meant, send the steps from {index} on again without writing it again"
    )


def _step_failure(index: int, step: Step, error: _CaughtStepError, took_input: bool) -> _StepStop:
    """Turn a refused, handed-off, waiting or failed step into its report and the batch's stop."""
    match error:
        case ApprovalNoted():
            note: str = f"Not done yet: {noted_in_batch_text(error.note)}."
            return _StepStop(
                _step_report(index, step, "failed", note, "not_sent"),
                "a step waits for the user's note to be read",
            )
        case ApprovalParked():
            return _StepStop(
                _step_report(index, step, "failed", error.message, "not_sent"),
                "a step waits for the user",
            )
        case PolicyDenied() | ApprovalRejected():
            detail: str = f"Not allowed: {error.message}. Do not retry this step or look for a way around it."
            return _StepStop(_step_report(index, step, "failed", detail, "not_sent"), "a step was not allowed")
        case HandedOff():
            handed: str = f"the user handled this step themselves ({error.message})"
            return _StepStop(
                _step_report(index, step, "done", handed, "not_sent"),
                "the user took over this step; look at the screen before going on",
            )
        case OwnerAtTheMac():
            refused: JsonValue = error.context.get("background_refused")
            why: str = "" if refused is None else f" ({refused})"
            stopped: str = owner_back_note(index) if took_input else owner_here_note(index)
            return _StepStop(
                _step_report(index, step, "skipped", f"{WAITS_FOR_AWAY}{why}", "not_sent"),
                stopped,
                waits_from=index,
                came_back=took_input,
            )
        case ValueNotKept():
            return _StepStop(
                _step_report(index, step, "failed", str(error), "sent", (_VALUE_NOT_KEPT,)),
                "a step failed",
            )
        case DesktopError():
            return _StepStop(_step_report(index, step, "failed", str(error), _dispatch_of(error)), "a step failed")


def _done_outcome(
    index: int, step: Step, effect: Effect, sights: tuple[OutcomeCheck, ...], unverified: int | None
) -> tuple[StepReport, str | None, int | None]:
    """The report of a completed step, any stop from an unseen expected text, and the first unverified field step."""
    report: StepReport = _step_report(index, step, "done", effect.detail, "sent", (*effect.checks, *sights))
    stopped: str | None = None
    if holds_back(sights):
        stopped = (
            f"step {index} was sent, and what it was expected to show was not seen: look at the screen before "
            "going on, and do not send the step again unseen"
        )
    next_unverified: int | None = index if unverified is None and holds_back(effect.checks) else unverified
    return report, stopped, next_unverified


async def _move_pointer(
    overlay: PointerOverlay, pointing: set[str], thread_id: str, show: bool, step: Step, effect: Effect, who: str
) -> None:
    """Glide Dot's pointer to where ``step`` went and ripple there for a click or a press (items 706, 869)."""
    drawn: Point | None = effect.pointer if effect.pointer is not None else effect.aim
    if drawn is not None and show:
        pointing.add(thread_id)
        await overlay.move(drawn.x, drawn.y, step.action in _RIPPLES, label_of(who, step.action, effect.about))


async def _apply_switch(
    call: _EnvCall, config: DesktopConfig, env: StepEnv, state: ThreadDesktop, index: int, step: Step, effect: Effect
) -> tuple[StepEnv, ThreadDesktop, _StepStop | None]:
    """Update ``env`` and ``state`` after an ``activate`` step; keep ``step``'s report if the new front is unread."""
    if effect.switched_to is None:
        return env, state, None
    state = memory.targeting(state, effect.switched_to.pid)
    try:
        switched: StepEnv = await call(partial(_switch_job, config, env, state, effect.switched_to))
    except (FailSafeTriggered, DesktopPermissionError):
        raise
    except DesktopError as error:
        stop: _StepStop = _StepStop(_sent_unmeasured(index, step, effect, error), _unmeasured_stop(index, error))
        return replace(env, app=effect.switched_to), state, stop
    return switched, state, None


async def _settle_between_steps(
    call: _EnvCall, config: DesktopConfig, env: StepEnv, index: int, effect: Effect, stopped: str | None
) -> tuple[StepEnv, str | None]:
    """Pause after step ``index`` and stop if another application came forward before the next step (item 749)."""
    pause: float = config.settle_ms / 3000 if effect.opens_ui else _STEP_GAP_S
    await asyncio.sleep(pause)
    try:
        remeasured: StepEnv = await call(partial(_remeasure, env))
    except (FailSafeTriggered, DesktopPermissionError):
        raise
    except DesktopError as error:
        _log.warning("desktop_front_unread", step=index, error=error.message)
        return env, stopped if stopped is not None else _unmeasured_stop(index, error)
    taker: str | None = None if effect.switched_to is not None else _front_taken_by(env, remeasured)
    if taker is not None:
        return remeasured, f"{taker} came to the front after step {index}; look at the screen before going on"
    return remeasured, stopped


class DesktopSession:
    """Looks at and controls the Mac's desktop for the conversation threads of one run."""

    def __init__(
        self,
        config: DesktopConfig,
        failsafe_file: Path,
        browser_chrome: Callable[[], frozenset[int]],
        pointer: PointerOverlay | None = None,
        presence: OwnerPresence | None = None,
        background: DriverStart | None = None,
        *,
        owner_hold: RemoteHold | None = None,
    ) -> None:
        self.remote_hold = owner_hold if owner_hold is not None else RemoteHold(lambda *_: False)
        self._config: DesktopConfig = config
        # What starts the background driver of ``[desktop] background_driver`` (item 2007), on the first batch that
        # acts, and the driver it started; ``None`` when the setting is off: the steps take the Mac's own pointer.
        self._start_background: DriverStart | None = background
        self._background: RunningDriver | None = None
        # Why "auto" found no driver to use (item 2489), learnt on the first batch that needed one and kept for the
        # session: its steps take the Mac's own pointer, and each batch that has such a step says so.
        self._no_driver: NoDriver | None = None
        # Whether the owner is at the Mac (item 1890), which holds back the steps that take the pointer or the keyboard.
        # Only the daemon's session reads the Mac's clock of the last input: a test gives a clock of its own, or none,
        # and then nothing waits.
        self._presence: OwnerPresence | None = presence
        self._failsafe_file: Path = failsafe_file
        # Dot's own pointer on the screen (item 706), which shows where the steps go; it never does a step. A test
        # gives its own, or none is drawn: only the daemon's session starts the helper that draws it.
        self._pointer: PointerOverlay = pointer if pointer is not None else PointerOverlay(enabled=False)
        # The chats whose steps moved it since their run began, so that the end of the last one fades it.
        self._pointing: set[str] = set()
        # The pids of the Chromes Dot's browser works in (item 343), asked on the worker thread when a name is resolved.
        self._browser_chrome: Callable[[], frozenset[int]] = browser_chrome
        # The applications as the preview of a batch listed them, and when: the act that follows at once uses them
        # rather than listing them again (item 343).
        self._listed: tuple[float, tuple[AppInfo, ...]] | None = None
        self._pool: ThreadPoolExecutor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dot-desktop")
        self._lock: asyncio.Lock = asyncio.Lock()
        # When the batch that holds the desktop began to wait for the owner's answer about a step (monotonic seconds),
        # else None (item 555).
        self._asking_since: float | None = None
        self._threads: OrderedDict[str, ThreadDesktop] = OrderedDict()
        self._woken: dict[int, AXElement] = {}
        self._wake_tried: set[int] = set()
        self._hold: _Hold | None = None
        # The command line of each terminal application, by name, as far as Dot typed it since the line was last
        # empty; a terminal whose line cannot be told is not in it, so Return there runs code that is not judged.
        self._lines: dict[str, str] = {}
        # By chat whose run acts on the desktop (item 702): the application in front before its first act, and the
        # one its last act left in front. The end of the run gives the front back to the first while the second is
        # still there.
        self._fronts: dict[str, _Front] = {}

    async def _call[T](self, work: Callable[[], T], *, input_epoch: int | None = None) -> T:
        """``work`` on the desktop's worker thread. A call whose coroutine is cancelled (the run stopped, its tool timed
        out) cannot stop the thread: it sets the call's stop, which the steps' failsafe checks read between keys, so
        the step ends at the next check instead of typing on (item 747)."""
        stop = WorkerStop()

        def run() -> T:
            set_call_stop(stop)
            try:
                return work() if input_epoch is None else self.remote_hold.send(input_epoch, work, stop=stop)
            finally:
                set_call_stop(None)

        try:
            return await asyncio.get_running_loop().run_in_executor(self._pool, run)
        except asyncio.CancelledError:
            stop.set()
            raise

    async def _input[T](self, work: Callable[[], T]) -> T:
        return await self._call(work, input_epoch=self.remote_hold.ticket())

    @contextlib.asynccontextmanager
    async def _input_turn(self) -> AsyncIterator[None]:
        with self.remote_hold.plan(self.remote_hold.ticket()):
            async with self._turn():
                self.remote_hold.ticket()
                yield

    def _queue(self, work: Callable[[], None]) -> None:
        """``work`` on the desktop's worker thread, after what it runs now, not awaited: for what a cancelled call still
        owes (item 2220). A failure is logged, as nothing waits for it."""
        self._pool.submit(work).add_done_callback(_log_queued_failure)

    def _refuse_while_asking(self) -> None:
        since: float | None = self._asking_since
        if since is not None and time.monotonic() - since >= _ASKING_GRACE_S:
            raise DesktopError(
                "another run is waiting for the owner's answer about a step on the desktop, and no other run uses the "
                "desktop while it waits, since the owner may be doing that step by hand on this screen; try again "
                "later, or go on with what does not need the desktop",
                {},
            )

    @contextlib.asynccontextmanager
    async def _turn(self) -> AsyncIterator[None]:
        """One operation's turn at the desktop, which one run uses at a time. A run that finds the desktop held by a
        batch that waits for the owner's answer, which takes minutes, is told so at once instead of queueing behind it
        until its own tool times out (a batch's preview has no timeout at all): the lock is polled, so a run that was
        already queued when the wait began is told too (item 555)."""
        while True:
            self._refuse_while_asking()
            try:
                await asyncio.wait_for(self._lock.acquire(), _TURN_POLL_S)
            except TimeoutError:
                continue
            break
        try:
            yield
        finally:
            self._lock.release()

    async def _ask(self, reviewer: StepReviewer, review: StepReview) -> None:
        """Put a step to the reviewer, who may wait minutes for the owner's answer: the desktop stays held meanwhile
        (:meth:`_turn` says why to the runs that ask for it)."""
        self._asking_since = time.monotonic()
        try:
            await reviewer(review)
        finally:
            self._asking_since = None

    def _running(self) -> tuple[tuple[AppInfo, ...], frozenset[int]]:
        """The applications running now and the Chromes Dot's browser works in (worker thread)."""
        return apps.list_apps(), self._browser_chrome()

    def _listing_for_preview(self) -> tuple[AppInfo, ...]:
        """The applications for the preview of a batch, kept for the act that follows (worker thread)."""
        running: tuple[AppInfo, ...] = apps.list_apps()
        self._listed = (time.monotonic(), running)
        return running

    def _listing_for_act(self) -> tuple[AppInfo, ...]:
        """The applications for an act: the preview's when it listed them less than ``_LISTING_KEPT_S`` ago, as when the
        act follows its preview with no question to the owner between them, else listed now (worker thread). Each
        listing takes 25 ms (``lsappinfo``)."""
        listed: tuple[float, tuple[AppInfo, ...]] | None = self._listed
        self._listed = None
        if listed is not None and time.monotonic() - listed[0] < _LISTING_KEPT_S:
            return listed[1]
        return apps.list_apps()

    def _preview_in_worker(
        self, state: ThreadDesktop, name: str | None, steps: Sequence[Step], lines: Mapping[str, str]
    ) -> tuple[StepContext, ...]:
        return _preview_job(state, name, steps, lines, self._listing_for_preview(), self._browser_chrome())

    def _thread(self, thread_id: str) -> ThreadDesktop:
        found: ThreadDesktop | None = self._threads.get(thread_id)
        return found if found is not None else memory.fresh_thread()

    def _remember(self, thread_id: str, state: ThreadDesktop) -> None:
        self._threads[thread_id] = state
        self._threads.move_to_end(thread_id)
        while len(self._threads) > _THREAD_CAP:
            self._threads.popitem(last=False)

    # -- keeping the Mac awake -------------------------------------------------------------------------------------

    def _release_hold(self) -> None:
        hold: _Hold | None = self._hold
        self._hold = None
        if hold is not None:
            hold.process.terminate()
            hold.process.wait(timeout=_REAP_TIMEOUT_S)

    def _hold_awake(self, seconds: int) -> None:
        """Keep the Mac and its display awake for ``seconds``; a sleeping display is switched on."""
        self._release_hold()
        process: subprocess.Popen[bytes] = subprocess.Popen(
            [_CAFFEINATE, "-d", "-i", "-u", "-t", str(seconds)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._hold = _Hold(process=process, expires_at=time.monotonic() + seconds)

    def _keep_awake(self) -> None:
        hold: _Hold | None = self._hold
        alive: bool = hold is not None and hold.process.poll() is None
        if self._config.keep_awake and not (
            alive and hold is not None and hold.expires_at - time.monotonic() > _AWAKE_MARGIN_S
        ):
            self._hold_awake(self._config.keep_awake_s)

    def _check_screen(self) -> None:
        """Raise unless the screen can be seen and used; a sleeping display or a screen saver is woken first."""
        state = screen.screen_state(screen.windows_on_screen())
        if state == "locked":
            raise DesktopError("the Mac is locked; the user has to unlock it before the desktop can be used", {})
        if state != "ready":
            self._hold_awake(self._config.keep_awake_s if self._config.keep_awake else _IDLE_HOLD_S)
            time.sleep(_DISPLAY_WAKE_S)
            state = screen.screen_state(screen.windows_on_screen())
            if state != "ready":
                raise DesktopError(f"the screen is not usable ({state}) and could not be woken", {"state": state})
        self._keep_awake()

    # -- what must hold before an operation ------------------------------------------------------------------------

    def _prepare_listing(self) -> None:
        perms.require_accessibility()

    def _prepare_looking(self) -> None:
        perms.require_accessibility()
        self._check_screen()

    def _prepare_acting(self) -> None:
        perms.require_accessibility()
        actions.check_stop(self._config, self._failsafe_file)
        self._check_screen()

    def _prepare_screenshot(self) -> None:
        perms.require_screen_recording()
        self._check_screen()

    async def _prepare(self, job: Callable[[], None]) -> None:
        apps.ensure_window_server()
        await self._call(job)

    # -- looking ---------------------------------------------------------------------------------------------------

    async def _wake(self, app: AppInfo, probe: Callable[[], _Walk]) -> _Walk | None:
        """Ask an Electron or Chromium application to build its accessibility tree and wait until it has one.
        The application is told to stop again when nothing came of it."""
        self._wake_tried.add(app.pid)
        element: AXElement = await self._call(partial(ax.app_element, app.pid, self._config.ax_timeout_s))
        loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
        deadline: float = loop.time() + _WAKE_WAIT_S
        try:
            # Inside the try: a wake cancelled while the application does not answer it is rested all the same.
            await self._call(partial(ax.wake_accessibility, element))
            while loop.time() < deadline:
                await asyncio.sleep(_WAKE_POLL_S)
                walk: _Walk = await self._call(probe)
                if len(walk.snapshot.nodes) > _WAKE_THRESHOLD:
                    self._woken[app.pid] = element
                    _log.info("accessibility_woken", app=app.name, pid=app.pid, nodes=len(walk.snapshot.nodes))
                    return walk
        except asyncio.CancelledError:
            # Cancelled (the deadline of the look after a batch, item 2220, or the run's stop) while the worker thread
            # may be in a read that does not answer: the rest is queued behind it, not awaited, so the cancel ends the
            # wait.
            self._queue(partial(ax.rest_accessibility, element))
            raise
        except Exception:
            await self._call(partial(ax.rest_accessibility, element))
            raise
        await self._call(partial(ax.rest_accessibility, element))
        return None

    async def _look(
        self, state: ThreadDesktop, app: AppInfo, request: ViewRequest
    ) -> tuple[SnapshotView, ThreadDesktop]:
        """Take a view of ``app`` and the thread's memory after it."""
        _refuse_secrets(app)
        look: _Look = await self._call(partial(_look_from_now, app))
        remembered: AppMemory = memory.memory_of(state, app.pid)
        probe: Callable[[], _Walk] = partial(
            _walk_job,
            self._config,
            app.pid,
            request,
            _root_of(remembered, request, app),
            remembered.known,
            state.next_ref,
        )
        walk: _Walk = await self._call(probe)
        notes: list[str] = list(_notes_of(walk.snapshot))
        if (
            request.ref is None
            and request.scope != "menu_bar"
            and len(walk.snapshot.nodes) <= _WAKE_THRESHOLD
            and not _windowless(walk.snapshot.nodes)
            and app.pid not in self._wake_tried
        ):
            woken: _Walk | None = await self._wake(app, probe)
            if woken is None:
                notes.append(
                    "this application shows almost nothing to accessibility; use desktop_screenshot with app, which "
                    "captures its window without bringing it to the front and lists the text on it with the x, y of "
                    "each line, and act by coordinates"
                )
            else:
                walk = woken
                notes.append("accessibility was switched on for this application; it builds its elements on demand")
        # Asked again after the walk, which takes seconds: a value shown meanwhile may be in it (item 3772).
        await self._call(partial(_refuse_shown_since, look))
        key: str = views.view_key(request)
        result: views.ViewResult = views.build_view(
            views.app_view(app, walk.windows, walk.scale),
            views.heading_of(request, walk.snapshot.nodes),
            walk.snapshot,
            request,
            remembered.rendered.get(key),
            walk.scale,
            tuple(notes),
        )
        return result.view, memory.after_walk(state, app.pid, walk.snapshot, key, result.baseline)

    async def _closing_view(self, state: ThreadDesktop, app: AppInfo, max_chars: int) -> _Closing:
        """The window after a batch, at most ``max_chars`` of its text, or the reason there is none."""
        try:
            view, updated = await self._look(state, app, _window_view(max_chars))
        except FailSafeTriggered:
            raise
        except DesktopError as error:
            running: tuple[AppInfo, ...] = await self._call(apps.list_apps)
            if all(candidate.pid != app.pid for candidate in running):
                return None, f"{app.name} is no longer running", state
            return None, error.message, state
        return view, None, updated

    async def list_apps(self) -> tuple[AppView, ...]:
        """The applications that are open, the one with the keyboard focus first."""
        async with self._turn():
            await self._prepare(self._prepare_listing)
            return await self._call(partial(_list_job, self._config))

    async def snapshot(self, thread_id: str, app: str | None, request: ViewRequest) -> SnapshotView:
        async with self._turn():
            await self._prepare(self._prepare_looking)
            state: ThreadDesktop = self._thread(thread_id)
            running, preferred = await self._call(self._running)
            target: AppInfo = _pick_app(state, app, running, preferred)
            view, updated = await self._look(memory.targeting(state, target.pid), target, request)
            self._remember(thread_id, updated)
            return view

    async def screenshot(self) -> ScreenshotView:
        async with self._turn():
            await self._prepare(self._prepare_screenshot)
            return await self._without_pointer(partial(shots.take_screen, self._config))

    async def window_shot(self, thread_id: str, app: str) -> ScreenshotView:
        """A screenshot of ``app``'s front window as it stands, in front or behind other windows (item 2659): nothing
        is activated and nothing goes to the pointer or the keyboard, so it waits for nobody, and the application the
        conversation works in stays as it was. An application that holds passwords is never captured, nor Dot's own
        window while a secret of the vault may be on the screen."""
        async with self._turn():
            await self._prepare(self._prepare_screenshot)
            running, preferred = await self._call(self._running)
            target: AppInfo = _pick_app(self._thread(thread_id), app, running, preferred)
            _refuse_secrets(target)
            look: _Look = await self._call(partial(_look_from_now, target))
            shot: ScreenshotView = await self._call(partial(shots.take_window, self._config, target))
            await self._call(partial(_refuse_shown_since, look))
            return shot

    async def zoom(self, region: Rect) -> ScreenshotView:
        """A screenshot of ``region`` (model units) at the display's own sharpness."""
        async with self._turn():
            await self._prepare(self._prepare_screenshot)
            return await self._without_pointer(partial(shots.take_region, self._config, region))

    @property
    def pointer(self) -> PointerOverlay:
        """Dot's own pointer on the screen (item 706), which what else captures the screen takes off it first."""
        return self._pointer

    async def _without_pointer(self, capture: Callable[[], ScreenshotView]) -> ScreenshotView:
        """``capture`` with Dot's pointer off the screen (item 706): the model sees the screen, not Dot's arrow over
        what it is to read."""
        async with self._pointer.hidden():
            return await self._call(capture)

    async def read(self, thread_id: str, app: str | None, ref: int, offset: int, max_chars: int) -> TextRead:
        """The text of one element, ``max_chars`` of it from ``offset``."""
        async with self._turn():
            await self._prepare(self._prepare_looking)
            state: ThreadDesktop = self._thread(thread_id)
            running, preferred = await self._call(self._running)
            target: AppInfo = _pick_app(state, app, running, preferred)
            _refuse_secrets(target)
            look: _Look = await self._call(partial(_look_from_now, target))
            element: AXElement | None = memory.known_elements(memory.memory_of(state, target.pid)).get(ref)
            if element is None:
                raise DesktopError(
                    f"a{ref} is not an element of {target.name} that this conversation has been shown; "
                    "take a new snapshot first",
                    {"ref": f"a{ref}", "app": target.name},
                )
            label, text, total = await self._call(partial(ax.read_text, element, target.pid))
            await self._call(partial(_refuse_shown_since, look))
            self._remember(thread_id, memory.targeting(state, target.pid))
            return TextRead(label=label, text=text[offset : offset + max_chars], total_chars=total, offset=offset)

    async def read_clipboard(self) -> str | None:
        async with self._turn():
            return await self._call(hid.read_clipboard)

    async def write_clipboard(self, text: str) -> None:
        async with self._input_turn():
            await self._input(partial(hid.write_clipboard, text))

    # -- opening ---------------------------------------------------------------------------------------------------

    async def _wait_for_window(self, app: AppInfo, wait_s: float) -> _FirstWindow:
        """What the first window of ``app`` came to within ``wait_s``. One that may live in the menu bar alone is read
        by its signs once it showed no window for :data:`_SIGNS_ENOUGH_S` (item 4321)."""
        loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
        began: float = loop.time()
        deadline: float = began + wait_s
        while True:
            shown: bool = views.has_window(app.pid, await self._call(screen.windows_everywhere))
            asked: bool = shown or (app.kind == "accessory" and loop.time() - began >= _SIGNS_ENOUGH_S)
            if asked and await self._call(partial(_readable_job, self._config, app.pid)):
                return "readable"
            if loop.time() >= deadline:
                return "unreadable" if shown else "none"
            await asyncio.sleep(_WINDOW_POLL_S)

    async def open_app(self, thread_id: str, query: str, max_chars: int, bundle: str | None) -> OpenedApp:
        """Open (or bring forward) an application, make it the thread's target and show its window, at most
        ``max_chars`` of its text. ``bundle`` is the path a check of ``query`` came to, and is what starts
        (item 418)."""
        async with self._input_turn():
            await self._prepare(self._prepare_acting)
            await self._note_front_before(thread_id)
            working_in: int | None = self._thread(thread_id).pid
            try:
                opened, fresh = await self._input(
                    lambda: _open_job(self._config, query, self._browser_chrome(), bundle, working_in)
                )
            finally:
                await self._note_front_left(thread_id)
            _refuse_secrets(opened)
            _log.info("app_opened", app=opened.name, pid=opened.pid, fresh=fresh)
            state: ThreadDesktop = memory.targeting(self._thread(thread_id), opened.pid)
            window: _FirstWindow = await self._wait_for_window(
                opened, _FIRST_WINDOW_WAIT_S if fresh else _WINDOW_WAIT_S
            )
            if window != "readable":
                self._remember(thread_id, state)
                return OpenedApp(
                    app=await self._call(partial(_app_view_job, self._config, opened)), view=None, note=_NO_VIEW[window]
                )
            view, updated = await self._look(state, opened, _window_view(max_chars))
            self._remember(thread_id, updated)
            return OpenedApp(app=view.app, view=view, note=None)

    # -- acting ----------------------------------------------------------------------------------------------------

    def _open_env(
        self, state: ThreadDesktop, name: str | None, steps: Sequence[Step], secure_field: SecureFieldCheck
    ) -> StepEnv:
        """The environment of a batch (worker thread); the target comes to the front when the steps need it."""
        running: tuple[AppInfo, ...] = self._listing_for_act()
        preferred: frozenset[int] = self._browser_chrome()
        app: AppInfo = _pick_app(state, name, running, preferred)
        _refuse_secrets(app)
        _look_from_now(app)
        owner_here: bool = self._owner_here()
        # The driver starts with the first batch that has a step for it, and serves the batches after it.
        background: RunningDriver | None = (
            self._background_job() if any(actions.goes_in_background(step) for step in steps) else None
        )
        env: StepEnv = StepEnv(
            app=app,
            app_element=ax.app_element(app.pid, self._config.ax_timeout_s),
            elements=memory.known_elements(memory.memory_of(state, app.pid)),
            running=running,
            displays=screen.displays(),
            scale=screen.model_scale(screen.main_display().bounds, self._config.screenshot_max_edge),
            source=hid.make_source(),
            config=self._config,
            failsafe_file=self._failsafe_file,
            expected_front=None,
            expected_pointer=None,
            preferred=preferred,
            secure_field=secure_field,
            owner_here=owner_here,
            background=background,
        )
        actions.check_failsafe(env)
        # The front is the owner's while they are at the Mac (item 1890): the step that needs it waits for them to go.
        # The steps the background driver sends need no front (item 2007).
        on_the_mac: list[Step] = [step for step in steps if not actions.in_background(env, step)]
        if not owner_here and _needs_front(on_the_mac, memory.known_nodes(memory.memory_of(state, app.pid))):
            apps.activate(app, self._config.activate_timeout_s)
        return replace(env, expected_front=apps.frontmost_pid())

    def _background_job(self) -> RunningDriver | None:
        """The background driver for a batch (worker thread): the one running, or a new one when it stopped or a call
        broke it; ``None`` when ``[desktop] background_driver`` is off, or "auto" found none to use (item 2489). One
        that cannot start fails the batch: its steps do not go to the Mac's own pointer instead (item 2007)."""
        if self._start_background is None or self._no_driver is not None:
            return None
        if self._background is None or not self._background.alive:
            if self._background is not None:
                self._background.close()
            self._background = None
            started: RunningDriver | NoDriver = self._start_background()
            if isinstance(started, NoDriver):
                _log.warning("desktop_no_background_driver", reason=started.reason)
                self._no_driver = started
                return None
            self._background = started
        return self._background

    def _route_note(self, steps: Sequence[Step]) -> str | None:
        """What a batch's result says of the way its steps went when "auto" found no driver to use (item 2489): the
        steps that would go in the background take the Mac's own pointer and keyboard instead, and why."""
        if self._no_driver is None or not any(actions.goes_in_background(step) for step in steps):
            return None
        return (
            "no background driver: the clicks, typing, keys and scrolls of this batch use the Mac's own pointer and "
            f"keyboard (they wait while the owner is at the Mac): {self._no_driver.reason}"
        )

    async def _run_step(self, env: StepEnv, step: Step, index: int, reviewer: StepReviewer) -> Effect:
        """Review a step, then perform it; a wait is only a pause."""
        if step.action == "wait":
            seconds: float = _seconds_of(step)
            await asyncio.sleep(seconds)
            return Effect(detail=f"waited {seconds:g} s", pointer=None, opens_ui=False, switched_to=None)
        typed: dict[str, str] = self._lines
        try:
            # A step reads what it touches, and one in the background has a picture taken of the window (item 3772).
            look: _Look = await self._call(partial(_look_from_now, env.app))
            inspection: Inspection = await self._call(partial(actions.inspect_step, env, step, typed))
            await self._call(partial(_refuse_shown_since, look))
            actions.refuse_secrets(inspection.context)
            # No terminal line is known while the step is reviewed and runs: one that is refused, taken over or fails
            # halfway may leave any text behind.
            self._lines = {}
            asked_at: float = time.monotonic()
            await self._ask(
                reviewer,
                StepReview(
                    index=index,
                    step=step,
                    description=describe_step(step),
                    context=inspection.context,
                    target=inspection.target,
                ),
            )
            await self._call(partial(_look_from_now, env.app))  # the answer may have taken minutes
        except (FailSafeTriggered, DesktopPermissionError):
            raise
        except DesktopError as error:
            # Reading what the step touches, and its review, send nothing to any application (item 1146).
            raise DesktopStepNotSent(error.message, error.context) from error
        # An answer that took a while may have been given with the mouse, on this Mac: the pointer is not where the step
        # before left it, and that is no one else at the mouse (item 683's check of it). The step still goes to what it
        # was reviewed for, not to whatever is there after the wait (item 555).
        if time.monotonic() - asked_at > _ANSWERED_AT_ONCE_S:
            env = replace(env, expected_pointer=None)
        # The owner may have come back to answer the review at the Mac (item 1890): read again as the step goes.
        env = replace(env, owner_here=self._owner_here())
        effect: Effect = await self._execute(env, step, inspection)
        self._lines = safety.lines_after(typed, step, inspection.context)
        return replace(effect, about=inspection.target)

    def _owner_here(self) -> bool:
        """Whether the owner is at the Mac, so that no step may take the pointer or the keyboard (item 1890)."""
        return self._config.input_only_when_away and self._presence is not None and not self._presence.away()

    async def _execute(self, env: StepEnv, step: Step, inspection: Inspection) -> Effect:
        """Perform a step on the worker thread. A step of the background driver posts nothing to the Mac's own input
        (item 2007): its span, which may take seconds, is not Dot's own, so that the owner's return meanwhile is seen.
        One the driver refused before sending anything goes the Mac's own way (item 2489), as any other step of it."""
        if actions.in_background(env, step):
            try:
                return await self._input(partial(actions.execute_step, env, step, inspection))
            except DriverRefused as refused:
                return await self._on_the_mac(
                    env, step, partial(actions.execute_refused, env, step, inspection, refused)
                )
        return await self._on_the_mac(env, step, partial(actions.execute_step, env, step, inspection))

    async def _on_the_mac(self, env: StepEnv, step: Step, job: Callable[[], Effect]) -> Effect:
        """Run ``job``, a step that may post to the Mac's own input, and note that input as Dot's own (item 1890):
        macOS's clock of the last input counts it as a touch, which must not read as the owner's."""
        presence: OwnerPresence | None = self._presence
        if presence is None or env.owner_here or not (step.action == "click" or actions.takes_input(step)):
            return await self._input(job)
        began: float = presence.now()
        try:
            effect: Effect = await self._input(job)
        except BaseException as error:
            # A paused step posted nothing; an interrupted admitted step may have posted.
            if not isinstance(error, DesktopInputPaused):
                presence.note_own_input(began, presence.now())
            raise
        # A click done as a press through accessibility posted nothing, and leaves the owner's input as it was.
        if actions.takes_input(step) or effect.pointer is not None:
            presence.note_own_input(began, presence.now())
        return effect

    async def until_away(self, cancel: asyncio.Event, limit_s: float) -> float | None:
        """Wait until the owner has stepped away (item 1890): the seconds it took, or ``None`` once ``limit_s`` went by
        with them at the Mac. A session that reads no presence does not wait. Raises when the run is stopped."""
        loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
        began: float = loop.time()
        while self._owner_here():
            waited: float = loop.time() - began
            if waited >= limit_s:
                return None
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(cancel.wait(), min(_AWAY_POLL_S, limit_s - waited))
            if cancel.is_set():
                raise RunCancelled("the run was stopped while it waited for the owner to step away", {})
        return loop.time() - began

    async def _run_steps(
        self,
        thread_id: str,
        state: ThreadDesktop,
        env: StepEnv,
        steps: Sequence[Step],
        reviewer: StepReviewer,
        who: str = DOT_NAME,
        first: int = 1,
    ) -> _Batch:
        """Run the steps in order until one fails, is refused or is taken over by the user, each with whether it went
        out and what was checked of it (item 1146). The batch stops too at a step whose expected words were not seen,
        and before a step that acts on what the steps before it left when one of their own checks is not verified, and
        at a step that would take the pointer or the keyboard while the owner is at the Mac (item 1890). The steps are
        numbered from ``first``: a batch that waited for the owner goes on with the rest of its steps."""
        reports: list[StepReport] = []
        stopped: str | None = None
        waits_from: int | None = None
        # Whether a step of the batch took the pointer or the keyboard: one that then waits for the owner says that
        # they came back (item 1890).
        took_input: bool = False
        came_back: bool = False
        side_effects: bool = False
        unverified: int | None = None
        expect_left: float = _EXPECT_BATCH_S

        last: int = first + len(steps) - 1
        for index, step in enumerate(steps, start=first):
            stopped = _unverified_stop(unverified, index, step) if stopped is None else stopped
            if stopped is not None:
                reports.append(_step_report(index, step, "skipped", "", "not_sent"))
                continue
            env = replace(env, owner_here=self._owner_here())
            try:
                await self._refuse_shown_already(env.app, step)
                effect: Effect = await self._run_step(env, step, index, reviewer)
            except DesktopInputPaused as pause:
                stopped = pause.message
                reports.append(_step_report(index, step, "skipped", stopped, "not_sent"))
                continue
            except FailSafeTriggered:
                raise
            except (PolicyDenied, ApprovalRejected, HandedOff, DesktopError) as error:
                stop: _StepStop = _step_failure(index, step, error, took_input)
                reports.append(stop.report)
                stopped, waits_from, came_back = stop.stopped, stop.waits_from, stop.came_back
                continue
            await _move_pointer(self._pointer, self._pointing, thread_id, self._config.show_pointer, step, effect, who)
            side_effects = side_effects or step.has_side_effects()
            took_input = took_input or actions.takes_mac_input(env, step) or effect.pointer is not None
            pointer = effect.pointer if effect.pointer is not None else env.expected_pointer
            env = replace(env, expected_pointer=pointer)
            env, state, switch_stop = await _apply_switch(self._call, self._config, env, state, index, step, effect)
            if switch_stop is not None:
                reports.append(switch_stop.report)
                stopped = switch_stop.stopped
                continue
            sights: tuple[OutcomeCheck, ...] = ()
            if step.expect_text is not None:
                began: float = time.monotonic()
                sights = (await self._await_expected(env.app, step.expect_text, expect_left),)
                expect_left = max(0.0, expect_left - (time.monotonic() - began))
            done_report, stopped, unverified = _done_outcome(index, step, effect, sights, unverified)
            reports.append(done_report)
            if index < last:
                env, stopped = await _settle_between_steps(self._call, self._config, env, index, effect, stopped)
        return _Batch(
            reports=tuple(reports),
            stopped=stopped,
            env=env,
            state=state,
            side_effects=side_effects,
            waits_from=waits_from,
            came_back=came_back,
        )

    async def _shows(self, app: AppInfo, text: str) -> bool:
        """Whether the front window of ``app`` shows ``text`` (:func:`_shows_job`), under the rules a look at it
        holds: a password manager's window, and Dot's own while the vault shows a secret, are never read."""
        _refuse_secrets(app)
        look: _Look = await self._call(partial(_look_from_now, app))
        seen: bool = await self._call(partial(_shows_job, self._config, app.pid, text))
        await self._call(partial(_refuse_shown_since, look))
        return seen

    async def _refuse_shown_already(self, app: AppInfo, step: Step) -> None:
        """Refuse, before it goes, a step that expects to see words the window shows already (item 1146): seen after
        the step, they could not tell what the step did. A window that cannot be read is refused too."""
        if step.expect_text is None:
            return
        try:
            shown: bool = await self._shows(app, step.expect_text)
        except (FailSafeTriggered, DesktopPermissionError):
            raise
        except DesktopError as error:
            raise DesktopStepNotSent(
                f"the window could not be read for the expected text before the step ({error.message}), so nothing "
                "was sent; take a new desktop_snapshot, or leave expect_text out",
                error.context,
            ) from error
        if shown:
            raise DesktopStepNotSent(already_shown("the expected text"), {"app": app.name})

    async def _await_expected(self, app: AppInfo, text: str, left_s: float) -> OutcomeCheck:
        """The words a step that went out was expected to show (item 1146), looked for in the window of ``app`` every
        :data:`_EXPECT_POLL_S` within what is left of :data:`_EXPECT_WAIT_S` and of the batch's ``left_s``: seen is
        verified, not seen uncertain. A window that cannot be read at a look does not show them at that look."""
        began: float = time.monotonic()
        room: float = min(_EXPECT_WAIT_S, left_s)
        end: SightEnd = "timeout" if room > 0 else "no_time"
        unread: str | None = None
        while True:
            try:
                seen: bool = await self._shows(app, text)
                unread = None
            except (FailSafeTriggered, DesktopPermissionError):
                raise
            except DesktopError as error:
                seen, unread = False, error.message
            if seen:
                end = "seen"
                break
            if time.monotonic() - began >= room:
                break
            await asyncio.sleep(_EXPECT_POLL_S)
        check: OutcomeCheck = judge_sight(_EXPECTED_TEXT, end, time.monotonic() - began, _LOOK_AGAIN)
        if unread is None:
            return check
        # The last look could not read the window: not seen is then said with why.
        _log.warning("desktop_expected_unread", app=app.name, error=unread)
        return check.model_copy(update={"evidence": f"{check.evidence}; the window could not be read ({unread})"})

    async def act(
        self,
        thread_id: str,
        app: str | None,
        steps: Sequence[Step],
        reviewer: StepReviewer,
        secure_field: SecureFieldCheck,
        max_chars: int,
        who: str = DOT_NAME,
        first: int = 1,
    ) -> ActOutcome:
        """Perform a batch of steps in one application, each reviewed first, and show the window afterwards, at most
        ``max_chars`` of its text. ``secure_field`` decides what a step does at a secure text field: a step it refuses
        fails and stops the batch. ``who`` is the name Dot's pointer says does the steps (item 869). ``first`` is the
        number of the first step: a batch that waited for the owner to step away goes on from there (item 1890), and
        ``waits_from`` of the outcome names the step that waits."""
        async with self._input_turn():
            await self._prepare(self._prepare_acting)
            await self._note_front_before(thread_id)
            if self._config.show_pointer:
                # Started now, the helper is ready to draw by the time the first step has gone somewhere.
                await self._pointer.warm()
            state: ThreadDesktop = self._thread(thread_id)
            env: StepEnv = await self._input(partial(self._open_env, state, app, steps, secure_field))
            _log.info("desktop_act", thread=thread_id, app=env.app.name, steps=len(steps))
            batch: _Batch = await self._run_steps(
                thread_id, memory.targeting(state, env.app.pid), env, steps, reviewer, who, first
            )
            closed: _Closing | None = None
            try:
                async with asyncio.timeout(CLOSING_DEADLINE_S):
                    closed = await self._close_batch(batch, max_chars)
            except TimeoutError:
                _log.warning("desktop_closing_timed_out", thread=thread_id, app=batch.env.app.name)
            # The worker thread may still be in the look that ran out of time: nothing more is asked of it here, so that
            # the result goes back now (the front left is noted at the next batch's end).
            view, note, updated = (
                closed if closed is not None else (None, closing_timeout_note(CLOSING_DEADLINE_S), batch.state)
            )
            self._remember(thread_id, updated)
            if closed is not None:
                await self._note_front_left(thread_id)
            return ActOutcome(
                steps=batch.reports,
                stopped=batch.stopped,
                view=view,
                view_note=note,
                waits_from=batch.waits_from,
                owner_came_back=batch.came_back,
                route_note=self._route_note(steps),
            )

    async def _close_batch(self, batch: _Batch, max_chars: int) -> _Closing:
        """The window after ``batch``: once it has settled when a step changed something, then read."""
        if batch.side_effects:
            quiet_s: float = self._config.settle_quiet_ms / 1000
            await self._call(partial(ax.wait_until_quiet, batch.env.app.pid, quiet_s, self._config.settle_ms / 1000))
        return await self._closing_view(batch.state, batch.env.app, max_chars)

    async def own_input[T](self, work: Awaitable[T]) -> T:
        """Await ``work``, which may post input to the Mac outside a step (an AppleScript's keys through System Events),
        and note its span as Dot's own (item 2221): macOS's clock of the last input counts it as a touch, which
        must not read as the owner's return. The presence is read first, so that the owner's own last input is known
        before Dot's hides it."""
        presence: OwnerPresence | None = self._presence
        if presence is None:
            return await work
        presence.away()
        began: float = presence.now()
        try:
            result = await work
        except BaseException as error:
            if not isinstance(error, DesktopInputPaused):
                presence.note_own_input(began, presence.now())
            raise
        presence.note_own_input(began, presence.now())
        return result

    async def preview(self, thread_id: str, app: str | None, steps: Sequence[Step]) -> tuple[StepContext, ...]:
        """The context of each step as far as it is known before anything runs: used to judge a batch up front."""
        async with self._turn():
            await self._prepare(self._prepare_listing)
            return await self._call(partial(self._preview_in_worker, self._thread(thread_id), app, steps, self._lines))

    # -- giving the front back ------------------------------------------------------------------------------------

    async def _note_front_before(self, thread_id: str) -> None:
        if self._config.give_front_back and thread_id not in self._fronts:
            self._fronts[thread_id] = _Front(before=await self._call(_front_or_none), epoch=self.remote_hold.ticket())

    async def _note_front_left(self, thread_id: str) -> None:
        front: _Front | None = self._fronts.get(thread_id)
        if front is not None:
            front.left = await self._call(_front_or_none)

    def _give_front_job(self, front: _Front) -> str | None:
        """Bring ``front.before`` forward again when the application the run left in front still is (worker thread);
        return its name, or ``None`` when nothing was done."""
        now: int | None = _front_or_none()
        if front.before is None or front.left is None or now != front.left or now == front.before:
            return None
        previous: AppInfo | None = next((app for app in apps.list_apps() if app.pid == front.before), None)
        if previous is None:
            return None
        apps.activate(previous, self._config.activate_timeout_s)
        return previous.name

    async def end_of_run(self, thread_id: str) -> None:
        """Give the front of the Mac back once a run that acted on the desktop has ended (item 702): the application
        that was in front before its first act comes forward again, when the one its last act left in front is still
        there. Nothing is done when the owner went to another application meanwhile, when that application has quit,
        while another run's acts on the desktop are under way (it would be pulled from under them), or while a batch
        waits for the owner's answer. A failure is logged; the run has ended all the same. The text of the last
        screenshot goes first (item 4430), in the desktop's thread, after a read that a stopped run left going."""
        self._queue(ocr.forget_frame)
        if thread_id in self._pointing:
            self._pointing.discard(thread_id)
            if not self._pointing:
                await self._pointer.rest()
        front: _Front | None = self._fronts.pop(thread_id, None)
        if front is None or self._fronts or self._lock.locked():
            return
        try:
            async with self._turn():
                name: str | None = await self._call(partial(self._give_front_job, front), input_epoch=front.epoch)
        except (DesktopInputPaused, DesktopError) as error:
            _log.info("desktop_front_not_given_back", thread=thread_id, error=error.message)
            return
        if name is not None:
            _log.info("desktop_front_given_back", thread=thread_id, app=name)

    # -- closing ---------------------------------------------------------------------------------------------------

    def _shutdown_job(self, woken: Mapping[int, AXElement]) -> None:
        for element in woken.values():
            ax.rest_accessibility(element)
        self._release_hold()
        if self._background is not None:
            self._background.close()
            self._background = None

    async def close(self) -> None:
        """Let go of everything: applications woken for accessibility rest, the wake-lock ends, the thread stops."""
        woken: dict[int, AXElement] = dict(self._woken)
        self._woken = {}
        await self._pointer.aclose()
        await self._call(partial(self._shutdown_job, woken))
        self._pool.shutdown(wait=False, cancel_futures=True)
