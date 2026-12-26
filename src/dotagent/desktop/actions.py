"""Desktop steps on the worker thread: what a step touches, then the step itself.

Everything here blocks (accessibility calls, CGEvent posting) and runs on the session's single worker thread.
``inspect_step`` only reads. ``execute_step`` re-reads everything it depends on, because a human approval may have taken
minutes between the two, refuses a step whose target is no longer the one that was reviewed, and is the only function
that moves the pointer or presses keys.
"""

import math
import re
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import partial
from math import hypot
from pathlib import Path
from typing import Literal

from dotagent.config import DesktopConfig
from dotagent.core.errors import (
    DesktopError,
    DesktopPermissionError,
    DesktopStepNotSent,
    FailSafeTriggered,
    OwnerAtTheMac,
    ValueNotKept,
)
from dotagent.core.logs import get_logger
from dotagent.core.outcomes import OutcomeCheck, judge_added, still_on_its_way
from dotagent.desktop import apps, ax, cua, screen
from dotagent.desktop import input as hid
from dotagent.desktop.ax import ElementState
from dotagent.desktop.call_stop import check_call_stop
from dotagent.desktop.chords import Chord, key_of, parse_chord
from dotagent.desktop.cua import BackgroundDriver, CuaResult, DriverRefused
from dotagent.desktop.input import EventSource
from dotagent.desktop.safety import (
    DESKTOP_CLICKABLE_ROLES,
    AppRole,
    StepContext,
    enters_text,
    judged_element,
    step_role,
)
from dotagent.desktop.types import (
    DEFAULT_SCROLL_PX,
    AppInfo,
    AXElement,
    DisplayInfo,
    Point,
    Rect,
    Step,
    StepAction,
    WindowInfo,
    parse_ref,
    presses_return,
)
from dotagent.policy.elements import Element, typing_reasons

_log = get_logger("dotagent.desktop.actions")

# The steps that take the Mac's own pointer or keyboard, or its front (item 1890): their events go where the owner's
# hands are. A click on a ref may be done as a press through accessibility (:func:`pressed_on_click`), and takes them
# only when it is not (:func:`_claim_input`); press, focus, set_value and menu go through accessibility; wait pauses.
INPUT_ACTIONS: frozenset[str] = frozenset(
    {"double_click", "right_click", "hover", "type", "paste", "key", "scroll", "drag", "activate"}
)

_CORNER_PT: float = 2.0
_DRIFT_PT: float = 12.0
_HIT_TEST_HOPS: int = 4
_MENU_ROLES: frozenset[str] = frozenset({"AXMenu", "AXMenuItem", "AXMenuBar", "AXMenuBarItem"})
_TOGGLE_ROLES: frozenset[str] = frozenset({"AXCheckBox", "AXRadioButton"})
_WIDE_TOGGLE_PT: float = 48.0
_TOGGLE_BOX_PT: float = 10.0
_ACTION_UNSUPPORTED: frozenset[int] = frozenset({-25206, -25208})
# What an application answers when it has nothing to say about a point, which is not the same as not answering: it has
# no such attribute, does not implement accessibility, or gives no value. A click there is a click on nothing, since
# coordinates are for what accessibility does not show (item 555).
_SAYS_NOTHING: frozenset[int] = frozenset({-25205, -25208, -25212})
_WHEEL_CHUNK_PX: int = 400
_DRAG_PX_PER_MOVE: float = 12.0
_MIN_DRAG_MOVES: int = 8
_MAX_DRAG_MOVES: int = 40
_HOVER_HOLD_S: float = 0.15
_FOCUS_SETTLE_S: float = 0.05
# How long a field is read again for the text a step typed or pasted into it (item 1146): the keys reach the
# application after the step returns.
_READ_BACK_WAIT_S: float = 1.0
_READ_BACK_POLL_S: float = 0.05
# A value set through accessibility reaches the field without a key: the field shows it, but the application's own
# handlers of what is typed (a check, a filter, a form's model) may never see it, and reading the field back reads only
# what was written (the desktop bank's digits field, item 1222). Uncertain, never verified.
_VALUE_KEPT: OutcomeCheck = OutcomeCheck(
    condition="the application took the value set",
    status="uncertain",
    evidence="the field shows it, read back after the step",
    reason=(
        "set through accessibility, no key reached the application, whose own checks and saves may not see it: where "
        "it must take the value as input (a form it checks or saves), click the field and type it"
    ),
)
_LABEL_CLIP: int = 50
_SCROLL_UNITS: dict[str, tuple[int, int]] = {"down": (0, -1), "up": (0, 1), "right": (-1, 0), "left": (1, 0)}
_NO_APP: AppInfo = AppInfo(
    pid=0, name="the desktop", bundle_id=None, bundle_path="", kind="background", frontmost=False
)


@dataclass(frozen=True, slots=True)
class Inspection:
    """What a reviewer needs to judge a step: its context, and a short description of what it touches. ``pid`` is the
    application it touches (0 for none), which a step approved after a wait is compared against (item 555)."""

    context: StepContext
    target: str
    pid: int = 0
    # The application a drag lets go on (item 982), 0 for none.
    drop_pid: int = 0
    # The kind of the element it touches, as macOS names it, empty for none (item 4315).
    role: str = ""


# What a step does at a secure text field, on the worker thread: called with the step's inspection and what the step
# does ("typing", "pasting", "setting a value"), it returns to let the text in and raises to refuse.
type SecureFieldCheck = Callable[[Inspection, str], None]


def refuse_secure_field(inspection: Inspection, what: str) -> None:
    """The secure-field check of every mode but yolo (item 429): nothing goes into a secure text field."""
    raise DesktopError(
        f"{what} into a secure text field is refused in this mode: a password or a code is the user's here. "
        "Ask the user to type it themselves, or go on without it",
        {"target": inspection.target},
    )


def enter_secure_field(_inspection: Inspection, _what: str) -> None:
    """The check a yolo run keeps at a secure text field (item 443): the text goes in. A yolo run asks nothing, and a
    password or a code it was given — or read from the mail that carried it — is the run's to type."""


@dataclass(frozen=True, slots=True)
class StepEnv:
    """What the worker thread needs to resolve and perform the steps of one batch.

    ``expected_front`` is the application that held the keyboard focus after the previous step and ``expected_pointer``
    where the previous pointer step left the pointer; a difference means that something else interfered.
    ``secure_field`` decides what a step does at a secure text field. ``owner_here`` is whether the owner is at the Mac
    as the step begins (item 1890): a step that would take the pointer or the keyboard is then not sent, unless it goes
    through ``background`` (item 2007), which takes neither.
    """

    app: AppInfo
    app_element: AXElement
    elements: Mapping[int, AXElement]
    running: tuple[AppInfo, ...]
    displays: tuple[DisplayInfo, ...]
    scale: float
    source: EventSource
    config: DesktopConfig
    failsafe_file: Path
    expected_front: int | None
    expected_pointer: Point | None
    # The Chromes Dot's browser works in, which a name that fits several applications means (item 343).
    preferred: frozenset[int]
    secure_field: SecureFieldCheck
    owner_here: bool
    # The background driver the steps that would take the pointer or the keyboard go through (item 2007), ``None``
    # when ``[desktop] background_driver`` is off: they then take the Mac's own, as before.
    background: BackgroundDriver | None = None


@dataclass(frozen=True, slots=True)
class Target:
    """What a step acts upon: the control (if one was found), the application it belongs to and the title of the
    window it is in (``None`` when there is none); for a step that presses Return, the default button of that window."""

    ref: int | None
    state: ElementState | None
    owner: AppInfo
    point: Point | None
    window: str | None
    default_button: Element | None = None


@dataclass(frozen=True, slots=True)
class Effect:
    """What a step did: the sentence for the report, where it left the pointer, whether the UI needs time to react.
    ``aim`` is where a step done through accessibility went, the pointer left where it was: Dot's own pointer is drawn
    there (item 869); ``about`` what the step went to, as its review named it, which the pointer's label says."""

    detail: str
    pointer: Point | None
    opens_ui: bool
    switched_to: AppInfo | None
    aim: Point | None = None
    about: str = ""
    # What the step checked of itself (item 1146): the field it wrote into, read back.
    checks: tuple[OutcomeCheck, ...] = ()


def _clip(text: str, limit: int) -> str:
    flat: str = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"


def _named(state: ElementState | None) -> str:
    if state is None:
        return "the point"
    role: str = "secure field" if state.secure() else state.role.removeprefix("AX").lower()
    return f'{role} "{_clip(state.label, _LABEL_CLIP)}"' if state.label else role


def _where(target: Target, scale: float) -> str:
    place: str = ""
    if target.point is not None and target.ref is None:
        place = f" at ({round(target.point.x * scale)}, {round(target.point.y * scale)})"
    ref: str = f" a{target.ref}" if target.ref is not None else ""
    return f"{_named(target.state)}{ref}{place} in {target.owner.name}"


def _in_corner(point: Point) -> bool:
    """Whether ``point`` (global points) is in the top-left corner of the main display, the one with the menu bar,
    whose top-left is the origin of the global space. A display left of it or above it has negative points, which are
    not that corner (item 2528): the pointer resting at the top of such a display stopped every step."""
    return 0 <= point.x <= _CORNER_PT and 0 <= point.y <= _CORNER_PT


def check_stop(config: DesktopConfig, failsafe_file: Path) -> None:
    """Stop everything when the user asked for it: the STOP file exists or the pointer sits in the top-left corner."""
    if failsafe_file.exists():
        raise FailSafeTriggered(
            f"the file {failsafe_file} exists; delete it to allow desktop control again",
            {"file": str(failsafe_file)},
        )
    if config.failsafe_corner and _in_corner(screen.pointer_location()):
        raise FailSafeTriggered("the pointer is in the top-left corner of the main screen", {})


def check_failsafe(env: StepEnv) -> None:
    check_stop(env.config, env.failsafe_file)
    check_call_stop()


def check_typing(env: StepEnv, inspection: Inspection) -> None:
    """Between the keys of a text typed key by key: the emergency stop (:func:`check_failsafe`), and the keyboard
    still with the application the step was reviewed in (``inspection.pid``, item 2527). Keys go to whichever
    application holds the keyboard: a notification clicked or a window that came forward over seconds of typing would
    take the rest of the text, Return included, without its own review, a terminal's shell running its lines."""
    check_failsafe(env)
    front: int | None = apps.frontmost_pid()
    if front == inspection.pid:
        return
    holder: str = "no application" if front is None else _app_for(env, front, "").name
    raise DesktopError(
        f"{holder} took the keyboard focus while the text was typed into {inspection.target}, so the rest of the "
        "text was not typed: part of it may be in the field; read it before typing again",
        {"pid": front, "expected_pid": inspection.pid},
    )


def check_drift(env: StepEnv) -> None:
    """Refuse to go on when the pointer is not where the previous step left it: someone else is using the mouse."""
    expected: Point | None = env.expected_pointer
    if expected is None:
        return
    actual: Point = screen.pointer_location()
    if hypot(actual.x - expected.x, actual.y - expected.y) > _DRIFT_PT:
        raise DesktopError(
            "the pointer is no longer where the previous step left it, so someone else may be using the mouse; "
            "the remaining steps were not run",
            {
                "expected": f"({expected.x:.0f}, {expected.y:.0f})",
                "actual": f"({actual.x:.0f}, {actual.y:.0f})",
            },
        )


def _check_corner(env: StepEnv, point: Point) -> None:
    if env.config.failsafe_corner and _in_corner(point):
        raise DesktopError(
            "the target is in the top-left corner of the main screen, which is the emergency-stop corner and is never "
            "clicked",
            {"x": round(point.x * env.scale), "y": round(point.y * env.scale)},
        )


def _required(value: str | None, what: str) -> str:
    if value is None:
        raise DesktopError(f"the step has no {what}", {})
    return value


def _app_for(env: StepEnv, pid: int, window_owner: str) -> AppInfo:
    known: AppInfo | None = next((app for app in env.running if app.pid == pid), None)
    if known is not None:
        return known
    return AppInfo(
        pid=pid, name=window_owner or f"pid {pid}", bundle_id=None, bundle_path="", kind="accessory", frontmost=False
    )


def _ref_number(raw: str) -> int:
    try:
        return parse_ref(raw)
    except ValueError as error:
        raise DesktopError(str(error), {"ref": raw}) from error


def _element_for(env: StepEnv, raw: str) -> tuple[int, AXElement]:
    number: int = _ref_number(raw)
    element: AXElement | None = env.elements.get(number)
    if element is None:
        raise DesktopError(
            f"a{number} is not an element of {env.app.name} that desktop_snapshot has shown; take a new snapshot of "
            "that application (pass app when it is not the one you were working in)",
            {"ref": raw, "pid": env.app.pid},
        )
    return number, element


def _state_of(env: StepEnv, number: int, element: AXElement) -> ElementState:
    try:
        return ax.read_state(element, env.app.pid)
    except DesktopPermissionError:
        raise
    except DesktopError as error:
        raise DesktopError(
            f"a{number} cannot be read any more ({error.message}); take a new snapshot",
            {**error.context, "ref": f"a{number}"},
        ) from error


def _window_title(element: AXElement | None, app: AXElement, pid: int) -> str | None:
    """The title of the window a step acts in: the one ``element`` is in, else the focused window of the application;
    ``None`` when the application has no window."""
    window: AXElement | None = None if element is None else ax.window_of(element, pid)
    if window is None:
        window = ax.focused_window(app, pid)
    return None if window is None else ax.title_of(window, pid)


def _default_button(element: AXElement | None, app: AXElement, pid: int) -> Element | None:
    """The button Return presses in the window or sheet ``element`` is in (item 555), as the control it is."""
    state: ElementState | None = ax.default_button_of(element, app, pid)
    return None if state is None else judged_element(state.role, state.label, state.value)


def _app_window_title(env: StepEnv, owner: AppInfo) -> str | None:
    """The title of the focused window of ``owner``; ``None`` for the desktop itself."""
    if owner.pid == _NO_APP.pid:
        return None
    root: AXElement = (
        env.app_element if owner.pid == env.app.pid else ax.app_element(owner.pid, env.config.ax_timeout_s)
    )
    return _window_title(None, root, owner.pid)


def _peek_ref(env: StepEnv, raw: str, presses_return: bool = False) -> Target:
    number, element = _element_for(env, raw)
    return Target(
        ref=number,
        state=_state_of(env, number, element),
        owner=env.app,
        point=None,
        window=_window_title(element, env.app_element, env.app.pid),
        default_button=_default_button(element, env.app_element, env.app.pid) if presses_return else None,
    )


def _to_points(env: StepEnv, x: float, y: float) -> Point:
    """The point of the screen a model coordinate stands for. A screenshot shows the main display only, so a coordinate
    stands for a point of that display: one that falls on another display, or on none, is refused (item 751)."""
    point: Point = Point(x / env.scale, y / env.scale)
    shown: tuple[DisplayInfo, ...] = tuple(display for display in env.displays if display.main) or env.displays
    if not any(display.bounds.contains(point) for display in shown):
        raise DesktopError(
            f"({x:g}, {y:g}) is outside the screen a screenshot shows (the main display); "
            "take a desktop_screenshot to see the coordinates",
            {"x": x, "y": y},
        )
    return point


@dataclass(frozen=True, slots=True)
class _Hit:
    """What accessibility finds under a point: the control, the application it belongs to and the title of its window.
    ``failed`` is why the application would not say, which is not the same as there being nothing there (``state`` and
    ``pid`` are then ``None`` as well)."""

    state: ElementState | None
    pid: int | None
    title: str | None
    failed: str | None = None


def _hit_test(env: StepEnv, point: Point) -> _Hit:
    """The control under a point, the application it belongs to and the title of its window (item 555)."""
    try:
        found: AXElement | None = ax.element_at(point, env.config.ax_timeout_s)
        if found is None:
            return _Hit(None, None, None)
        pid: int = ax.pid_of(found)
        control: AXElement = ax.enclosing(found, pid, DESKTOP_CLICKABLE_ROLES, _HIT_TEST_HOPS)
        window: AXElement | None = ax.window_of(found, pid)
        title: str | None = None if window is None else ax.title_of(window, pid)
        return _Hit(ax.read_state(control, pid), pid, title)
    except DesktopPermissionError:
        raise
    except DesktopError as error:
        _log.warning("hit_test_failed", x=point.x, y=point.y, error=error.message, **error.context)
        if error.context.get("code") in _SAYS_NOTHING:
            return _Hit(None, None, None)
        return _Hit(None, None, None, error.message)


def _peek_point(env: StepEnv, x: float, y: float) -> Target:
    point: Point = _to_points(env, x, y)
    window = screen.window_at(point, screen.windows_on_screen())
    hit: _Hit = _hit_test(env, point)
    if hit.failed is not None:
        # A click on a control nobody read could be on a Pay, a Send or a Delete, or in Dot's own window: it does not
        # go as a click on nothing (item 555), as a ref that cannot be read does not either.
        raise DesktopError(
            f"the application under ({x:g}, {y:g}) did not say what is there ({hit.failed}), so nothing was done; take "
            "a new desktop_snapshot and press or click by ref, or try again",
            {"x": x, "y": y},
        )
    if hit.pid is not None:
        owner: AppInfo = _app_for(env, hit.pid, window.owner if window is not None and window.pid == hit.pid else "")
    elif window is not None:
        owner = _app_for(env, window.pid, window.owner)
    else:
        owner = _NO_APP
    # The title of the window the control is in, from accessibility, which gives it whether or not macOS lets Dot see
    # the screen; else the window server's, when the window is the owner's (it is empty without Screen Recording); else
    # the owner's focused window, which need not be the one under the point (item 555).
    title: str | None = hit.title
    if not title and window is not None and window.pid == owner.pid:
        title = window.title
    return Target(ref=None, state=hit.state, owner=owner, point=point, window=title or _app_window_title(env, owner))


def _window_frame(env: StepEnv) -> Rect:
    window: AXElement | None = ax.focused_window(env.app_element, env.app.pid)
    frame: Rect | None = None if window is None else ax.frame_of(window, env.app.pid)
    if frame is None:
        raise DesktopError(f"{env.app.name} has no window to scroll in; give a ref or x and y", {"pid": env.app.pid})
    return frame


def _peek(env: StepEnv, ref: str | None, x: float | None, y: float | None) -> Target:
    if ref is not None:
        return _peek_ref(env, ref)
    if x is not None and y is not None:
        return _peek_point(env, x, y)
    return Target(
        ref=None,
        state=None,
        owner=env.app,
        point=_window_frame(env).center(),
        window=_app_window_title(env, env.app),
    )


def _context(target: Target, lines: Mapping[str, str]) -> StepContext:
    state: ElementState | None = target.state
    role: AppRole = step_role(
        target.owner.name, target.owner.bundle_id, target.window, None if state is None else state.label
    )
    return StepContext(
        role=role,
        app=target.owner.name,
        element=None if state is None else judged_element(state.role, state.label, state.value),
        secure=state is not None and state.secure(),
        line=lines.get(target.owner.name) if role == "terminal" else None,
        default_button=target.default_button,
    )


def _inspection(env: StepEnv, lines: Mapping[str, str], target: Target) -> Inspection:
    return Inspection(
        context=_context(target, lines),
        target=_where(target, env.scale),
        pid=target.owner.pid,
        role="" if target.state is None else target.state.role,
    )


def _keyboard_target(env: StepEnv, presses_return: bool = False) -> Target:
    """The focused field of the application that has the keyboard, provided that is the one the steps expect; for a
    step that presses Return, with the default button of its window."""
    pid: int | None = apps.frontmost_pid()
    if pid is None:
        raise DesktopError("no application has the keyboard focus right now; activate one first", {})
    if env.expected_front is not None and pid != env.expected_front:
        taker: AppInfo = _app_for(env, pid, "")
        raise DesktopError(
            f"{taker.name} has the keyboard focus, not the application the previous step left in front; "
            "the keys would go to the wrong place, so nothing was typed. Use activate to choose where the keys go",
            {"pid": pid, "expected_pid": env.expected_front},
        )
    owner: AppInfo = env.app if pid == env.app.pid else _app_for(env, pid, "")
    root: AXElement = env.app_element if pid == env.app.pid else ax.app_element(pid, env.config.ax_timeout_s)
    return _focused_target(owner, root, presses_return)


def _app_keyboard_target(env: StepEnv, presses_return: bool) -> Target:
    """The focused field of the batch's own application, in front or not: where the background driver's keys go
    (item 2007), so that the review judges the field they reach."""
    return _focused_target(env.app, env.app_element, presses_return)


def _keyboard_target_of(env: StepEnv, step: Step, presses_return: bool) -> Target:
    """Where a keyboard step without a ref goes: the field in front, or the batch's own application's in the
    background."""
    if in_background(env, step):
        return _app_keyboard_target(env, presses_return)
    return _keyboard_target(env, presses_return)


def _focused_target(owner: AppInfo, root: AXElement, presses_return: bool) -> Target:
    pid: int = owner.pid
    focused: AXElement | None = ax.focused_element(root, pid)
    state: ElementState | None = None if focused is None else ax.read_state(focused, pid)
    return Target(
        ref=None,
        state=state,
        owner=owner,
        point=None,
        window=_window_title(focused, root, pid),
        default_button=_default_button(focused, root, pid) if presses_return else None,
    )


def _require_keyboard(env: StepEnv) -> None:
    """Refuse to send keys unless the application of the step's ref holds the keyboard, as the previous step left it:
    keys go to the frontmost application, whichever control a step focused in another (the code review's Y2)."""
    pid: int | None = apps.frontmost_pid()
    if pid != env.app.pid:
        holder: str = "No application" if pid is None else _app_for(env, pid, "").name
        raise DesktopError(
            f"{holder} has the keyboard focus, not {env.app.name}, whose control the step names; the keys would go "
            f"to the wrong place, so nothing was typed. Use activate to bring {env.app.name} to the front",
            {"pid": pid, "expected_pid": env.app.pid},
        )
    if env.expected_front is not None and pid != env.expected_front:
        raise DesktopError(
            f"{env.app.name} took the keyboard focus after the previous step left it with another application, so "
            "someone else may be using the Mac; nothing was typed",
            {"pid": pid, "expected_pid": env.expected_front},
        )


def refuse_secrets(context: StepContext) -> None:
    """Refuse, in every approval mode, a step that touches an application holding passwords or keys: such an
    application is never controlled."""
    if context.role == "secrets":
        raise DesktopError(f"{context.app} holds passwords or keys; it is never controlled", {"app": context.app})
    if context.drop is not None:
        refuse_secrets(context.drop)


def _presses_return(step: Step) -> bool:
    """Whether a step presses Return with no modifier, the key or a line break typed: it presses the default button of
    the window the keyboard is in (item 555)."""
    if step.action == "type":
        return presses_return(step.text or "")
    if step.action == "key" and step.key is not None:
        chord = parse_chord(step.key)
        return chord.key == "return" and not chord.modifiers
    return False


def inspect_step(env: StepEnv, step: Step, lines: Mapping[str, str]) -> Inspection:
    """What the step touches, read from the machine right now: the application, the control and whether it is secret;
    ``lines`` holds the command line of each terminal application as far as Dot typed it."""
    presses_return: bool = _presses_return(step)
    match step.action:
        case "click" | "double_click" | "right_click" | "hover" | "scroll":
            return _inspection(env, lines, _peek(env, step.ref, step.x, step.y))
        case "drag":
            # Where it lets go is read too (item 982): what is dropped there is judged with what was taken.
            taken: Inspection = _inspection(env, lines, _peek(env, step.ref, step.x, step.y))
            landing: Target = _peek(env, step.to_ref, step.to_x, step.to_y)
            drop: StepContext = _context(landing, lines)
            return replace(taken, context=taken.context.model_copy(update={"drop": drop}), drop_pid=landing.owner.pid)
        case "press" | "focus" | "set_value":
            return _inspection(env, lines, _peek_ref(env, _required(step.ref, "ref")))
        case "type" | "paste":
            if step.ref is not None:
                return _inspection(env, lines, _peek_ref(env, step.ref, presses_return))
            return _inspection(env, lines, _keyboard_target_of(env, step, presses_return))
        case "key":
            return _inspection(env, lines, _keyboard_target_of(env, step, presses_return))
        case "menu" | "wait":
            return _inspection(
                env,
                lines,
                Target(ref=None, state=None, owner=env.app, point=None, window=_app_window_title(env, env.app)),
            )
        case "activate":
            named: AppInfo | None = apps.find_app(
                _required(step.text, "application"), env.running, env.preferred, env.app.pid
            )
            owner: AppInfo = named or env.app
            return _inspection(
                env, lines, Target(ref=None, state=None, owner=owner, point=None, window=_app_window_title(env, owner))
            )


def _window_frame_of(env: StepEnv, element: AXElement) -> Rect | None:
    window: object | None = ax.read_optional(element, "AXWindow", env.app.pid)
    return None if window is None else ax.frame_of(window, env.app.pid)


def _visible_frame(env: StepEnv, element: AXElement, state: ElementState) -> Rect | None:
    """The frame of an element when its centre can be clicked: on a display and inside its window (menus excepted)."""
    frame: Rect | None = state.frame
    if frame is None or min(frame.width, frame.height) <= 1:
        return None
    centre: Point = frame.center()
    if not any(display.bounds.contains(centre) for display in env.displays):
        return None
    if state.role in _MENU_ROLES:
        return frame
    window: Rect | None = _window_frame_of(env, element)
    if window is not None and not window.contains(centre):
        return None
    return frame


def _bring_into_view(env: StepEnv, number: int, element: AXElement) -> Rect:
    state: ElementState = _state_of(env, number, element)
    frame: Rect | None = _visible_frame(env, element, state)
    if frame is not None:
        return frame
    try:
        ax.show_in_view(element, env.app.pid)
    except DesktopError as error:
        raise DesktopError(
            f"a{number} is outside the visible part of its window and cannot be scrolled into view ({error.message})",
            {**error.context, "ref": f"a{number}"},
        ) from error
    frame = _visible_frame(env, element, _state_of(env, number, element))
    if frame is None:
        raise DesktopError(
            f"a{number} is not visible on the screen (scrolled away, hidden or in a minimized window); "
            "scroll to it or take a new snapshot",
            {"ref": f"a{number}"},
        )
    return frame


def _check_uncovered(env: StepEnv, number: int, state: ElementState, point: Point) -> None:
    if state.role in _MENU_ROLES:
        return
    pid: int | None = _hit_test(env, point).pid
    if pid is not None and pid != env.app.pid:
        covering: AppInfo = _app_for(env, pid, "")
        raise DesktopError(
            f"a{number} is covered by a window of {covering.name}; close or move it, or activate {env.app.name} first",
            {"ref": f"a{number}", "covering_pid": pid},
        )


def _press_point(frame: Rect, state: ElementState) -> Point:
    """Where an element is pressed: its centre, except for a wide checkbox or radio button, whose empty trailing space
    ignores clicks, so the box at its leading edge is pressed instead."""
    centre: Point = frame.center()
    if state.role in _TOGGLE_ROLES and frame.width > _WIDE_TOGGLE_PT:
        return Point(frame.x + _TOGGLE_BOX_PT, centre.y)
    return centre


def _point_for(env: StepEnv, ref: str | None, x: float | None, y: float | None) -> Point:
    """Where the pointer goes for a step: the press point of a ref's fresh frame, the given point, or the window
    centre."""
    if ref is not None:
        number, element = _element_for(env, ref)
        frame: Rect = _bring_into_view(env, number, element)
        state: ElementState = _state_of(env, number, element)
        point: Point = _press_point(frame, state)
        _check_uncovered(env, number, state, point)
        return point
    if x is not None and y is not None:
        return _to_points(env, x, y)
    return _window_frame(env).center()


def _check_secure(env: StepEnv, inspection: Inspection, what: str) -> None:
    if inspection.context.secure:
        env.secure_field(inspection, what)


def _focus(env: StepEnv, raw: str) -> None:
    number, element = _element_for(env, raw)
    ax.set_attribute(element, "AXFocused", True, env.app.pid)
    time.sleep(_FOCUS_SETTLE_S)
    if not _state_of(env, number, element).focused:
        raise DesktopError(
            f"a{number} did not take the keyboard focus; click it first", {"ref": f"a{number}", "pid": env.app.pid}
        )


def _effect(detail: str, pointer: Point | None, opens_ui: bool, aim: Point | None = None) -> Effect:
    return Effect(detail=detail, pointer=pointer, opens_ui=opens_ui, switched_to=None, aim=aim)


def _aim_at(env: StepEnv, number: int, element: AXElement, state: ElementState | None = None) -> Point | None:
    """Where Dot's own pointer is drawn for a step done through accessibility (item 869, after vercel-labs/
    agent-desktop's cursor): the element's press point while it shows on a display, read before the step, from
    ``state`` when the step read it already. It only shows, so it never fails the step: an element it cannot read is
    drawn nowhere; with the pointer off (``show_pointer``) nothing is read."""
    if not env.config.show_pointer:
        return None
    try:
        known: ElementState = state if state is not None else _state_of(env, number, element)
        frame: Rect | None = _visible_frame(env, element, known)
    except DesktopError:
        return None
    return None if frame is None else _press_point(frame, known)


def _aim_at_ref(env: StepEnv, ref: str | None) -> Point | None:
    """:func:`_aim_at` for the step's ``ref``, if it names one."""
    if ref is None:
        return None
    try:
        number, element = _element_for(env, ref)
    except DesktopError:
        return None
    return _aim_at(env, number, element)


# The roles a click on whose ref is a press through accessibility (item 862, after vercel-labs/agent-desktop): the
# element does what a click does, with the pointer left where the owner has it and their front window left in front.
PRESSED_ON_CLICK: frozenset[str] = frozenset(
    {
        "AXButton",
        "AXCheckBox",
        "AXRadioButton",
        "AXMenuItem",
        "AXMenuBarItem",
        "AXMenuButton",
        "AXPopUpButton",
        "AXLink",
        "AXDisclosureTriangle",
    }
)


def pressed_on_click(step: Step, role: str | None, enabled: bool) -> bool:
    """Whether ``step`` is a plain click on the ref of an enabled element of :data:`PRESSED_ON_CLICK`: one click,
    with no key held, which is done as a press."""
    return (
        step.action == "click"
        and step.ref is not None
        and not step.modifiers
        and enabled
        and role is not None
        and role in PRESSED_ON_CLICK
    )


def takes_input(step: Step) -> bool:
    """Whether ``step`` surely takes the pointer, the keyboard or the front (item 1890): a click but one on a ref,
    which a press through accessibility may do instead, and every step of :data:`INPUT_ACTIONS`."""
    if step.action == "click":
        return step.ref is None or bool(step.modifiers)
    return step.action in INPUT_ACTIONS


def in_background(env: StepEnv, step: Step) -> bool:
    """Whether ``step`` goes through the batch's background driver (item 2007): one runs and the step is one it
    sends (:func:`goes_in_background`)."""
    return env.background is not None and goes_in_background(step)


def goes_in_background(step: Step) -> bool:
    """Whether a background driver sends ``step`` (item 2007): a click, a double and a right click with no key held
    (a held key needs the Mac's own keyboard state), typing, a paste, a scroll and a key the driver names. A hover, a
    drag, a click with a key held and activate stay on the Mac's own pointer and keyboard, and so wait while the owner
    is at the Mac (item 1890); press, focus, set_value and menu go through accessibility as before."""
    match step.action:
        case "click" | "double_click" | "right_click":
            return not step.modifiers
        case "type" | "paste" | "scroll":
            return True
        case "key":
            return step.key is not None and key_of(step.key) in cua.KEYS
        case _:
            return False


def takes_mac_input(env: StepEnv, step: Step) -> bool:
    """Whether ``step`` takes the Mac's own pointer, keyboard or front as ``env`` sends it: :func:`takes_input`, unless
    it goes through the background driver."""
    return takes_input(step) and not in_background(env, step)


def _claim_input(env: StepEnv, step: Step) -> None:
    """Refuse, before anything of it goes, a step that would take the pointer, the keyboard or the front while the owner
    is at the Mac (item 1890)."""
    if env.owner_here:
        raise OwnerAtTheMac(
            f"{step.action} needs the Mac's own pointer and keyboard, and the owner is at the Mac; nothing was sent",
            {"action": step.action},
        )


def _click(env: StepEnv, step: Step, inspection: Inspection, count: int) -> Effect:
    if count == 1 and step.ref is not None:
        number, element = _element_for(env, step.ref)
        state: ElementState = _state_of(env, number, element)
        if pressed_on_click(step, state.role, state.enabled):
            pressed: Effect | None = _pressed(env, inspection, number, element, state)
            if pressed is not None:
                return pressed
            # It takes no press: the click is a real one, with its window in front, as any click is.
            _claim_input(env, step)
            apps.activate(env.app, env.config.activate_timeout_s)
        else:
            _claim_input(env, step)
            if apps.frontmost_pid() != env.app.pid:
                # The last view showed a control the batch would press, so its window was left behind; it is no longer
                # one (disabled meanwhile): a real click goes to its window in front, as every other click does.
                apps.activate(env.app, env.config.activate_timeout_s)
    point: Point = _point_for(env, step.ref, step.x, step.y)
    _check_corner(env, point)
    hid.post(hid.left_click_events(env.source, point, count, step.modifiers or ()))
    verb: str = "clicked" if count == 1 else "double-clicked"
    return _effect(f"{verb} {inspection.target}", point, True)


def _pressed(
    env: StepEnv, inspection: Inspection, number: int, element: AXElement, state: ElementState
) -> Effect | None:
    """A click on a ref done as a press through accessibility (item 862); ``None`` when the element takes no press."""
    aim: Point | None = _aim_at(env, number, element, state)
    try:
        ax.press(element, env.app.pid)
    except DesktopError as error:
        code: object = error.context.get("code")
        if not (isinstance(code, int) and code in _ACTION_UNSUPPORTED):
            raise
        return None
    return _effect(f"clicked {inspection.target} (through accessibility: the pointer did not move)", None, True, aim)


def _right_click(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    point: Point = _point_for(env, step.ref, step.x, step.y)
    _check_corner(env, point)
    hid.post(hid.right_click_events(env.source, point, step.modifiers or ()))
    return _effect(f"right-clicked {inspection.target}", point, True)


def _hover(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    if step.modifiers:
        raise DesktopError("hover does not take modifiers", {})
    point: Point = _point_for(env, step.ref, step.x, step.y)
    _check_corner(env, point)
    hid.post(hid.move_events(env.source, point, _HOVER_HOLD_S))
    return _effect(f"moved the pointer over {inspection.target}", point, False)


def _press(env: StepEnv, step: Step) -> Effect:
    number, element = _element_for(env, _required(step.ref, "ref"))
    state: ElementState = _state_of(env, number, element)
    aim: Point | None = _aim_at(env, number, element, state)
    try:
        ax.press(element, env.app.pid)
    except DesktopError as error:
        code: object = error.context.get("code")
        if isinstance(code, int) and code in _ACTION_UNSUPPORTED:
            raise DesktopError(
                f"a{number} ({_named(state)}) cannot be pressed through accessibility; use click on it",
                {**error.context, "ref": f"a{number}"},
            ) from error
        raise
    return _effect(f"pressed {_named(state)} a{number}", None, True, aim)


def _focus_step(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    aim: Point | None = _aim_at_ref(env, step.ref)
    _focus(env, _required(step.ref, "ref"))
    return _effect(f"focused {inspection.target}", None, False, aim)


def _normalised(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


# A number as it is said, with one decimal mark, and a percentage; "1,000" may be a thousand or one, so three digits
# behind a comma are none.
_NUMBER_SAID: re.Pattern[str] = re.compile(r"([-+]?\d+(?:\.\d+|,\d{1,2}|,\d{4,})?)\s*(%?)")
# How far from the number asked a control may come to rest, as a share of its range: a slider with marks goes to one.
_NUMBER_NEAR: float = 0.05


def number_wanted(text: str, held: ax.NumberHeld) -> float:
    """The number ``text`` asks of a control that holds one (item 4315): "0.7" and "0,7" as they stand, and "70%" as
    that share of its range. Pure."""
    said: re.Match[str] | None = _NUMBER_SAID.fullmatch(text.strip())
    if said is None:
        raise DesktopError("this control holds a number: give one such as 0.7, or a percentage such as 70%", {})
    wanted: float = float(said[1].replace(",", "."))
    if said[2]:
        if held.least is None or held.most is None:
            raise DesktopError("this control does not say its range, so a percentage says nothing: give a number", {})
        wanted = held.least + (held.most - held.least) * wanted / 100
    if (held.least is not None and wanted < held.least) or (held.most is not None and wanted > held.most):
        raise DesktopError(
            f"this control takes {_told(held.least)} to {_told(held.most)}, and {wanted:g} was asked; nothing was set",
            {},
        )
    return wanted


def _told(bound: float | None) -> str:
    return "any number" if bound is None else f"{bound:g}"


def number_taken(wanted: float, before: ax.NumberHeld, now: ax.NumberHeld) -> bool:
    """Whether a control asked for ``wanted`` took it: it stands there, or it moved and came to rest on a mark near it.
    One that did not move took nothing, however near it stood. Pure."""
    if math.isclose(now.value, wanted, rel_tol=1e-4, abs_tol=1e-4):
        return True
    span: float = (now.most or 0.0) - (now.least or 0.0) or abs(wanted) or 1.0
    return now.value != before.value and abs(now.value - wanted) <= _NUMBER_NEAR * abs(span)


def _set_number(
    env: StepEnv,
    inspection: Inspection,
    control: tuple[int, AXElement, ax.NumberHeld],
    wanted: float,
    aim: Point | None,
) -> Effect:
    """Set a control that holds a number, and read it back (:func:`number_taken`)."""
    number, element, before = control
    ax.set_attribute(element, "AXValue", wanted, env.app.pid)
    now: ax.NumberHeld | None = ax.number_held(element, inspection.role, env.app.pid)
    if now is None or not number_taken(wanted, before, now):
        told: str = "it cannot be read any more" if now is None else f"it stands at {now.value:g}"
        raise ValueNotKept(
            f"a{number} did not take {wanted:g}: {told}. Drag its handle, or click it and use the arrow keys",
            {"ref": f"a{number}", "wanted": wanted},
        )
    kept: Effect = _effect(f"set {inspection.target} to {now.value:g}", None, False, aim)
    return replace(kept, checks=(_VALUE_KEPT,))


def _set_value(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    _check_secure(env, inspection, "setting a value")
    number, element = _element_for(env, _required(step.ref, "ref"))
    wanted: str = _required(step.text, "text")
    aim: Point | None = _aim_at(env, number, element)
    held: ax.NumberHeld | None = (
        None if inspection.context.secure else ax.number_held(element, inspection.role, env.app.pid)
    )
    if held is not None:
        return _set_number(env, inspection, (number, element, held), number_wanted(wanted, held), aim)
    ax.set_attribute(element, "AXValue", wanted, env.app.pid)
    if inspection.context.secure:
        # A secure field is never read, so what it kept cannot be checked.
        return _effect(f"set the value of {inspection.target} ({len(wanted)} chars, not read back)", None, False, aim)
    _, actual, _ = ax.read_text(element, env.app.pid)
    if _normalised(actual) != _normalised(wanted):
        # What it holds is told by its length: a step's report never carries the text of a field (item 1146).
        raise ValueNotKept(
            f"a{number} did not keep the value: it holds {len(actual)} characters where {len(wanted)} were set. "
            "Click the field and use type or paste instead",
            {"ref": f"a{number}", "wanted_chars": len(wanted), "actual_chars": len(actual)},
        )
    kept: Effect = _effect(f"set the value of {inspection.target} ({len(wanted)} chars)", None, False, aim)
    return replace(kept, checks=(_VALUE_KEPT,))


@dataclass(frozen=True, slots=True)
class _Field:
    """The field a step's keys go to, and what it held before them; ``held`` is ``None`` for a field that is not read
    back (:func:`dotagent.desktop.ax.read_value`)."""

    element: AXElement
    pid: int
    held: str | None


def _field(element: AXElement, pid: int) -> _Field:
    return _Field(element=element, pid=pid, held=ax.read_value(element, pid))


def _field_of(env: StepEnv, ref: str | None) -> _Field | None:
    """The field a ``type`` or ``paste`` step writes into (item 1146): the element its ref names, or the one that has
    the keyboard in the application in front. ``None`` when there is none, or it cannot be read: the step is then not
    checked, and goes as before."""
    return _field_in(env, ref, apps.frontmost_pid)


def _field_in(env: StepEnv, ref: str | None, holder: Callable[[], int | None]) -> _Field | None:
    """:func:`_field_of`, with ``holder`` saying which application has the keyboard when the step names no ref."""
    try:
        if ref is not None:
            return _field(_element_for(env, ref)[1], env.app.pid)
        pid: int | None = holder()
        if pid is None:
            return None
        root: AXElement = env.app_element if pid == env.app.pid else ax.app_element(pid, env.config.ax_timeout_s)
        focused: AXElement | None = ax.focused_element(root, pid)
        return None if focused is None else _field(focused, pid)
    except DesktopPermissionError:
        raise
    except DesktopError as error:
        # The step goes as it did before there was a check, and its line says that nothing was checked.
        _log.warning("desktop_field_unread", when="before the step", error=error.message, **error.context)
        return None


def _written_checks(field: _Field | None, text: str) -> tuple[OutcomeCheck, ...]:
    """What a field holds once keys or a paste put ``text`` into it (item 1146), read again for up to
    :data:`_READ_BACK_WAIT_S` since the keys reach the application after the step returns: verified once the text is
    in it one more time than before; otherwise uncertain, never contradicted, as the keys may still be on their way.
    Nothing is checked for a text that presses Return or Tab (it may send or leave the field), for a field that is not
    read back, and for one that can no longer be read."""
    if field is None or field.held is None or hid.presses_keys(text):
        return ()
    waited: float = 0.0
    while True:
        try:
            now: str | None = ax.read_value(field.element, field.pid)
        except DesktopPermissionError:
            raise
        except DesktopError as error:
            _log.warning("desktop_field_unread", when="after the step", error=error.message, **error.context)
            return ()
        if now is None:
            return ()
        check: OutcomeCheck = judge_added(field.held, now, text)
        if check.status == "verified" or waited >= _READ_BACK_WAIT_S:
            return (still_on_its_way(check, waited),)
        time.sleep(_READ_BACK_POLL_S)
        waited += _READ_BACK_POLL_S


def _pastes(text: str, context: StepContext, threshold: int) -> bool:
    """Whether a type step's text goes in through the clipboard, faster than a key per character: a text longer than
    ``threshold`` (0: never) that presses no Return or Tab, into a field that is known, not secure and not one for a
    credential or a payment, and nothing key-like (the clipboard is shared with every application)."""
    return (
        0 < threshold < len(text)
        and context.element is not None
        and not context.secure
        and not hid.presses_keys(text)
        and not typing_reasons(context.element, text)
    )


def _type(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    text: str = _required(step.text, "text")
    if _pastes(text, inspection.context, env.config.paste_threshold_chars):
        return _paste(env, step, inspection)
    _check_secure(env, inspection, "typing")
    aim: Point | None = _aim_at_ref(env, step.ref)
    if step.ref is not None:
        _focus(env, step.ref)
        _require_keyboard(env)
    field: _Field | None = _field_of(env, step.ref)
    # A long text is typed key by key over seconds: the emergency stop ends it between keys (item 683), and so does
    # another application taking the keyboard (item 2527).
    hid.post(hid.text_events(env.source, text), partial(check_typing, env, inspection))
    typed: Effect = _effect(f"typed {len(text)} chars into {inspection.target}", None, False, aim)
    return replace(typed, checks=_written_checks(field, text))


def _paste(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    _check_secure(env, inspection, "pasting")
    aim: Point | None = _aim_at_ref(env, step.ref)
    if step.ref is not None:
        _focus(env, step.ref)
        _require_keyboard(env)
    text: str = _required(step.text, "text")
    field: _Field | None = _field_of(env, step.ref)
    hid.paste_text(env.source, text, env.config.paste_settle_ms / 1000)
    pasted: Effect = _effect(f"pasted {len(text)} chars into {inspection.target}", None, False, aim)
    return replace(pasted, checks=_written_checks(field, text))


def _checked_chord(env: StepEnv, key: str, inspection: Inspection) -> Chord:
    """The chord ``key`` names, once it may be pressed, by the Mac's own keys or by the background driver's: text into
    no password field, and no saved password pasted from the clipboard."""
    chord: Chord = parse_chord(key)
    if enters_text(chord):
        _check_secure(env, inspection, "typing")
    if chord.key == "v" and "cmd" in chord.modifiers:
        hid.check_pasteable()
    return chord


def _key(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    key: str = _required(step.key, "key")
    chord: Chord = _checked_chord(env, key, inspection)
    hid.post(hid.chord_events(env.source, chord))
    return _effect(f"pressed {key} in {inspection.context.app}", None, True)


def _scroll(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    point: Point = _point_for(env, step.ref, step.x, step.y)
    _check_corner(env, point)
    direction: str = _required(step.direction, "direction")
    unit_x, unit_y = _SCROLL_UNITS[direction]
    amount: int = step.amount or DEFAULT_SCROLL_PX
    remaining: int = amount
    while remaining > 0:
        chunk: int = min(remaining, _WHEEL_CHUNK_PX)
        hid.post(hid.scroll_events(env.source, point, unit_x * chunk, unit_y * chunk), partial(check_failsafe, env))
        remaining -= chunk
    return _effect(f"scrolled {direction} {amount} px over {inspection.target}", point, False)


def _event_number() -> int:
    return int(time.monotonic() * 1000) % 1_000_000 + 1


def _drag(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    start: Point = _point_for(env, step.ref, step.x, step.y)
    end: Point = _point_for(env, step.to_ref, step.to_x, step.to_y)
    _check_corner(env, start)
    _check_corner(env, end)
    moves: int = max(
        _MIN_DRAG_MOVES, min(_MAX_DRAG_MOVES, round(hypot(end.x - start.x, end.y - start.y) / _DRAG_PX_PER_MOVE))
    )
    hid.post(hid.drag_events(env.source, start, end, moves, _event_number()), partial(check_failsafe, env))
    destination: str = f"({round(end.x * env.scale)}, {round(end.y * env.scale)})"
    return _effect(f"dragged {inspection.target} to {destination}", end, True)


def _menu(env: StepEnv, step: Step) -> Effect:
    chosen: str = ax.choose_menu_item(env.app_element, env.app.pid, step.path or [])
    return _effect(f"chose {chosen} in {env.app.name}", None, True)


def _activate(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    """Bring forward the application the step names, resolved as its inspection resolved it (the thread's own copy
    first, item 750), and only when that is the copy the review judged: two running copies of one application must not
    resolve to one there and to the other here."""
    app: AppInfo = apps.require_app(_required(step.text, "application"), apps.list_apps(), env.preferred, env.app.pid)
    if app.pid != inspection.pid:
        raise DesktopError(
            f"{step.text!r} now names {app.name} (pid {app.pid}), not the copy the step was judged for (pid "
            f"{inspection.pid}); nothing was done. Name the pid of the one you mean",
            {"named": app.pid, "reviewed": inspection.pid},
        )
    apps.activate(app, env.config.activate_timeout_s)
    return Effect(detail=f"{app.name} is in front", pointer=None, opens_ui=True, switched_to=app)


# -- the background driver (item 2007) -------------------------------------------------------------------------------


def _driver(env: StepEnv) -> BackgroundDriver:
    if env.background is None:
        raise DesktopError("no background driver is running for this batch", {})
    return env.background


def _through(result: CuaResult) -> str:
    """How a step went through the driver, as its line says: the route it took and what it confirmed."""
    return (
        f"in the background through cua-driver, the pointer and the front left alone (route {result.route or 'unknown'}"
        f", {result.effect or 'not confirmed'})"
    )


def _sized_window_of(window: WindowInfo, pid: int) -> bool:
    return window.pid == pid and window.layer == 0 and window.bounds.width > 1 and window.bounds.height > 1


def _window_holding(env: StepEnv, point: Point) -> WindowInfo:
    """The batch's application's own window that holds ``point``, the frontmost of them, covered or not."""
    for window in screen.windows_on_screen():
        if _sized_window_of(window, env.app.pid) and window.bounds.contains(point):
            return window
    raise DesktopStepNotSent(
        f"no window of {env.app.name} on this screen holds the point, so the background driver has nowhere to send the "
        "step; nothing was sent. Take a new desktop_snapshot",
        {"x": point.x, "y": point.y, "pid": env.app.pid},
    )


def _focused_window(env: StepEnv) -> WindowInfo:
    """The batch's application's focused window, which holds the field the review judged: the window of this screen
    whose place is the one accessibility gives it."""
    focused: AXElement | None = ax.focused_window(env.app_element, env.app.pid)
    frame: Rect | None = None if focused is None else ax.frame_of(focused, env.app.pid)
    if frame is not None:
        for window in screen.windows_on_screen():
            if _sized_window_of(window, env.app.pid) and _same_place(window.bounds, frame):
                return window
    raise DesktopStepNotSent(
        f"{env.app.name}'s focused window is not on this screen, so the background driver has nowhere to send keys; "
        "nothing was sent",
        {"pid": env.app.pid},
    )


def _same_place(bounds: Rect, frame: Rect) -> bool:
    return all(
        abs(a - b) < 1.0
        for a, b in zip(
            (bounds.x, bounds.y, bounds.width, bounds.height),
            (frame.x, frame.y, frame.width, frame.height),
            strict=True,
        )
    )


def _pixel_in(env: StepEnv, driver: BackgroundDriver, window: WindowInfo, point: Point) -> tuple[int, int]:
    """``point`` in the pixels of a fresh capture of ``window``: the driver reads a step's x and y in the frame of the
    window's last capture (measured on 0.28.2), so the capture is taken right before the step."""
    with tempfile.TemporaryDirectory(prefix="dot-cua-") as folder:
        shot: CuaResult = driver.call(
            "get_window_state", cua.capture_args(env.app.pid, window.window_id, window.bounds, Path(folder) / "w.png")
        )
    return cua.pixel_of(point, cua.frame_of(shot.structured))


def _background_point(env: StepEnv, step: Step) -> Point:
    """Where a pointer step goes in the background: the press point of its ref, scrolled into view but not required
    to be uncovered (the event goes to the window, not to what is in front of it), the given point, or the window's
    centre."""
    if step.ref is not None:
        number, element = _element_for(env, step.ref)
        frame: Rect = _bring_into_view(env, number, element)
        return _press_point(frame, _state_of(env, number, element))
    if step.x is not None and step.y is not None:
        return _to_points(env, step.x, step.y)
    return _window_frame(env).center()


def _background_click(env: StepEnv, step: Step, inspection: Inspection, count: int) -> Effect:
    if count == 1 and step.ref is not None and step.action == "click":
        number, element = _element_for(env, step.ref)
        state: ElementState = _state_of(env, number, element)
        if pressed_on_click(step, state.role, state.enabled):
            pressed: Effect | None = _pressed(env, inspection, number, element, state)
            if pressed is not None:
                return pressed
    if step.ref is not None:
        number, element = _element_for(env, step.ref)
        role: str = _state_of(env, number, element).role
        if role in _MENU_ROLES:
            # A menu is a window of its own above the ordinary ones, which the driver's clicks do not reach.
            raise DesktopStepNotSent(
                f"a{number} is in a menu, which the background driver cannot click; nothing was sent. Press it, or "
                "choose it with menu and its path",
                {"ref": f"a{number}", "role": role},
            )
    driver: BackgroundDriver = _driver(env)
    point: Point = _background_point(env, step)
    window: WindowInfo = _window_holding(env, point)
    pixel: tuple[int, int] = _pixel_in(env, driver, window, point)
    button: Literal["left", "right"] = "right" if step.action == "right_click" else "left"
    check_call_stop()
    result: CuaResult = driver.call("click", cua.click_args(env.app.pid, window.window_id, pixel, button, count))
    verb: str = {"click": "clicked", "double_click": "double-clicked", "right_click": "right-clicked"}[step.action]
    return _effect(f"{verb} {inspection.target} {_through(result)}", None, True, point)


def _background_text(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    """A type or a paste step: the text goes into the field through accessibility where the field takes it and as the
    driver's own key events where it does not; the clipboard is left alone. It goes in pieces of
    :data:`cua.TEXT_CHUNK_CHARS`, the emergency stop checked before each, so that a stop ends it within one piece as it
    ends the Mac's own typing between keys (item 683)."""
    text: str = _required(step.text, "text")
    _check_secure(env, inspection, "typing" if step.action == "type" else "pasting")
    aim: Point | None = _aim_at_ref(env, step.ref)
    if step.ref is not None:
        _focus(env, step.ref)
    field: _Field | None = _field_in(env, step.ref, lambda: env.app.pid)
    window: WindowInfo = _focused_window(env)
    driver: BackgroundDriver = _driver(env)
    verb: str = "typed" if step.action == "type" else "pasted"
    results: list[CuaResult] = []
    sent: int = 0
    for piece in cua.chunks_of(text, cua.TEXT_CHUNK_CHARS):
        check_failsafe(env)
        check_call_stop()
        try:
            results.append(driver.call("type_text", cua.type_args(env.app.pid, window.window_id, piece)))
        except DriverRefused as refused:
            if not results:
                raise
            # Part of the text is in: the rest cannot go another way without typing that part twice (item 2489).
            raise DesktopError(
                f"cua-driver {verb} {sent} of {len(text)} chars into {inspection.target} and refused the rest: "
                f"{refused.message}",
                {"sent_chars": sent, "chars": len(text), "code": refused.code},
            ) from refused
        sent += len(piece)
    weakest: CuaResult = next((result for result in results if result.effect != "confirmed"), results[-1])
    written: Effect = _effect(
        f"{verb} {len(text)} chars into {inspection.target} {_through(weakest)}", None, False, aim
    )
    return replace(written, checks=_written_checks(field, text))


def _background_key(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    key: str = _required(step.key, "key")
    chord: Chord = _checked_chord(env, key, inspection)
    window: WindowInfo = _focused_window(env)
    check_call_stop()
    result: CuaResult = _driver(env).call(
        "press_key", cua.key_args(env.app.pid, window.window_id, chord.key, chord.modifiers)
    )
    return _effect(f"pressed {key} in {inspection.context.app} {_through(result)}", None, True)


def _background_scroll(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    driver: BackgroundDriver = _driver(env)
    direction: str = _required(step.direction, "direction")
    point: Point = _background_point(env, step)
    window: WindowInfo = _window_holding(env, point)
    pixel: tuple[int, int] = _pixel_in(env, driver, window, point)
    notches: int = cua.notches_of(step.amount or DEFAULT_SCROLL_PX)
    check_call_stop()
    result: CuaResult = driver.call("scroll", cua.scroll_args(env.app.pid, window.window_id, pixel, direction, notches))
    return _effect(
        f"scrolled {direction} {notches} notches (about {notches * cua.PX_PER_NOTCH} px) over {inspection.target} "
        f"{_through(result)}",
        None,
        False,
    )


def _in_background(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    """Perform a step through the background driver: to the batch's own application's window, whether it is in front
    or not, with the Mac's pointer and keyboard left to the owner, so it goes while they are at the Mac. The step was
    judged as any other; one whose target the review found in another application (a point covered by its window) is
    not sent, as the driver would reach the batch's application under it instead."""
    if inspection.pid != env.app.pid:
        raise DesktopStepNotSent(
            f"{inspection.target} is not {env.app.name}'s, and in the background a step goes to {env.app.name}'s own "
            "window, under whatever covers it; nothing was sent. Use a ref of its snapshot, or activate the "
            "application the point is in",
            {"pid": inspection.pid, "app_pid": env.app.pid},
        )
    match step.action:
        case "click":
            return _background_click(env, step, inspection, 1)
        case "double_click":
            return _background_click(env, step, inspection, 2)
        case "right_click":
            return _background_click(env, step, inspection, 1)
        case "type" | "paste":
            return _background_text(env, step, inspection)
        case "key":
            return _background_key(env, step, inspection)
        case "scroll":
            return _background_scroll(env, step, inspection)
        case _:
            raise DesktopError(f"{step.action} does not go through the background driver", {"action": step.action})


def _changed_since(reviewed: Inspection, fresh: Inspection) -> bool:
    """Whether a step would touch something else than the review judged: another application, kind of window, control
    or label, a default button that is another, a field that turned secret, or for a drag another place it lets go
    (item 982; the command line a terminal holds is not compared: the review reads it from what Dot typed, the step
    does not)."""
    before: StepContext = reviewed.context
    after: StepContext = fresh.context
    return _seen(reviewed.pid, reviewed.drop_pid, before) != _seen(fresh.pid, fresh.drop_pid, after)


def _seen(pid: int, drop_pid: int, context: StepContext) -> tuple[object, ...]:
    """What of a step's context is compared before it runs (:func:`_changed_since`), the place a drag lets go
    included, by its application's process as the start is."""
    drop: tuple[object, ...] = (
        ()
        if context.drop is None
        else (drop_pid, context.drop.role, context.drop.app, context.drop.element, context.drop.secure)
    )
    return (pid, context.role, context.app, context.element, context.secure, context.default_button, drop)


def _reviewed_again(env: StepEnv, step: Step, reviewed: Inspection) -> Inspection:
    """What ``step`` touches now, read again right before it goes. A step that may not go (the pointer is not where
    the step before left it, its target holds passwords, it would touch something else than ``reviewed``) raises
    :class:`DesktopStepNotSent`: no input went to any application (item 1146)."""
    try:
        # Someone else moving the pointer since the previous step stops the batch, as docs/safety.md says (item 683).
        check_drift(env)
        # Performing a step does not depend on what Dot typed on a terminal's line, only judging it does.
        inspection: Inspection = inspect_step(env, step, {})
        refuse_secrets(inspection.context)
        if _changed_since(reviewed, inspection):
            raise DesktopError(
                f"the screen changed after this step was reviewed: it was to touch {reviewed.target}, and it would "
                f"now touch {inspection.target}; nothing was done. Take a new desktop_snapshot and look again",
                {"reviewed": reviewed.target, "now": inspection.target},
            )
    except (FailSafeTriggered, DesktopPermissionError):
        raise
    except DesktopError as error:
        raise DesktopStepNotSent(error.message, error.context) from error
    return inspection


def execute_step(env: StepEnv, step: Step, reviewed: Inspection) -> Effect:
    """Perform one step. The failsafe is checked first and the context re-read, since time passed after the review: a
    question to the owner takes minutes, and a page can put another control where the one they approved was. A step that
    would touch something else than ``reviewed``, what the review judged and the owner approved, is not performed (item
    555)."""
    check_failsafe(env)
    inspection: Inspection = _reviewed_again(env, step, reviewed)
    check_call_stop()
    if in_background(env, step):
        # A refusal of the driver's, before it sent anything, raises :class:`DriverRefused`: the session then sends
        # the step the Mac's own way (:func:`execute_refused`), noting its input as Dot's own as for any such step.
        return _in_background(env, step, inspection)
    return _on_the_mac(env, step, inspection)


def execute_refused(env: StepEnv, step: Step, inspection: Inspection, refused: DriverRefused) -> Effect:
    """Perform a step the background driver refused before sending anything of it (item 2489): the application cannot
    take it in the background, so it goes the Mac's own way, as with the driver off, and its line says so and why.
    While the owner is at the Mac it waits for them to step away (item 1890); then the application comes to the front
    first, as the Mac's own keys and clicks go to the application in front. It was reviewed and re-read right before
    the driver refused it."""
    _log.info("desktop_background_refused", action=step.action, app=env.app.name, code=refused.code)
    if env.owner_here:
        raise OwnerAtTheMac(
            f"{step.action} needs the Mac's own pointer and keyboard, as cua-driver refused it in the background "
            f"({refused.code}), and the owner is at the Mac; nothing was sent",
            {"action": step.action, "background_refused": refused.message},
        )
    check_call_stop()
    apps.activate(env.app, env.config.activate_timeout_s)
    check_call_stop()
    # Dot brought the application to the front itself (``activate`` verifies it is): the front a typed step checks
    # against is this one now, not the one before, which would read Dot's own switch as someone else taking the
    # keyboard (the pre-push review).
    in_front: StepEnv = replace(env, expected_front=env.app.pid)
    effect: Effect = _on_the_mac(in_front, step, inspection)
    return replace(
        effect,
        detail=f"{effect.detail}, with the Mac's own pointer and keyboard: cua-driver refused it in the background "
        f"({refused.code})",
    )


type _PointerAction = Literal["click", "double_click", "right_click", "hover", "scroll", "drag"]
type _AccessibilityAction = Literal["press", "focus", "set_value", "menu"]
type _KeyboardAction = Literal["type", "paste", "key"]


def _mac_pointer(env: StepEnv, step: Step, inspection: Inspection, action: _PointerAction) -> Effect:
    """Perform a pointer, scroll or drag step on the Mac."""
    match action:
        case "click":
            return _click(env, step, inspection, 1)
        case "double_click":
            return _click(env, step, inspection, 2)
        case "right_click":
            return _right_click(env, step, inspection)
        case "hover":
            return _hover(env, step, inspection)
        case "scroll":
            return _scroll(env, step, inspection)
        case "drag":
            return _drag(env, step, inspection)


def _mac_accessibility(env: StepEnv, step: Step, inspection: Inspection, action: _AccessibilityAction) -> Effect:
    """Perform a step that goes through accessibility."""
    match action:
        case "press":
            return _press(env, step)
        case "focus":
            return _focus_step(env, step, inspection)
        case "set_value":
            return _set_value(env, step, inspection)
        case "menu":
            return _menu(env, step)


def _mac_keyboard(env: StepEnv, step: Step, inspection: Inspection, action: _KeyboardAction) -> Effect:
    """Perform a typing, paste or key step on the Mac's keyboard."""
    match action:
        case "type":
            return _type(env, step, inspection)
        case "paste":
            return _paste(env, step, inspection)
        case "key":
            return _key(env, step, inspection)


def _on_the_mac(env: StepEnv, step: Step, inspection: Inspection) -> Effect:
    """Perform a step with the Mac's own pointer and keyboard, or through accessibility, as with no background
    driver."""
    if takes_input(step):
        _claim_input(env, step)
    action: StepAction = step.action
    match action:
        case "click" | "double_click" | "right_click" | "hover" | "scroll" | "drag":
            return _mac_pointer(env, step, inspection, action)
        case "press" | "focus" | "set_value" | "menu":
            return _mac_accessibility(env, step, inspection, action)
        case "type" | "paste" | "key":
            return _mac_keyboard(env, step, inspection, action)
        case "activate":
            return _activate(env, step, inspection)
        case "wait":
            raise DesktopError("wait is performed by the session, not on the worker thread", {})
