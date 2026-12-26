"""Value types of the desktop connector: geometry, windows, applications, accessibility trees and steps.

Geometry is in screen points with the origin at the top-left of the main display (the space of CGEvent, the
accessibility API and the window list). The model never sees points: it sees *model units*, which are points times
the scale of ``model_scale``, so that a full-screen screenshot has exactly one pixel per model unit.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dotagent.core.outcomes import EXPECT_MIN_CHARS
from dotagent.core.outcomes import StepReport as StepReport
from dotagent.core.types import FrozenModel

type AXElement = object
"""An opaque ``AXUIElementRef``; only the accessibility module looks inside."""

type Modifier = Literal["cmd", "shift", "alt", "ctrl", "fn"]
type AppKind = Literal["regular", "accessory", "background"]
type ScreenState = Literal["ready", "locked", "display_asleep", "screensaver"]
type SnapshotScope = Literal["window", "all_windows", "menu_bar"]
type StepAction = Literal[
    "click",
    "double_click",
    "right_click",
    "hover",
    "press",
    "focus",
    "set_value",
    "type",
    "paste",
    "key",
    "scroll",
    "drag",
    "menu",
    "wait",
    "activate",
]

DEFAULT_SCROLL_PX: int = 400

_REF: re.Pattern[str] = re.compile(r"^a?(\d{1,7})$")


# The name of the desktop's acting tool, which a resumed run reads too (``agent/resume.py``): here, of the types, so
# that reading it loads none of the desktop's frameworks (item 1270).
DESKTOP_ACT_TOOL: str = "desktop_act"

# The roles of the elements a step acts on: what a snapshot numbers and a view counts (``ax``, ``render``, ``views``).
# Here, of the types, so that the pure parts that read it load without the accessibility frameworks (item 1270).
INTERACTIVE_ROLES: frozenset[str] = frozenset(
    {
        "AXButton",
        "AXCheckBox",
        "AXRadioButton",
        "AXTextField",
        "AXTextArea",
        "AXComboBox",
        "AXPopUpButton",
        "AXMenuButton",
        "AXMenuItem",
        "AXMenuBarItem",
        "AXLink",
        "AXSlider",
        "AXTab",
        "AXSwitch",
        "AXDisclosureTriangle",
        "AXIncrementor",
        "AXSearchField",
    }
)


# The roles whose words may sit in ``AXValue`` rather than in a title or description (item 4052): a static text
# carries its text there, and a heading, a group or a picture in web content may do the same, so a click on one is
# judged by that value when it has no label. Here, of the types, so the pure judgement reads it without the
# accessibility frameworks (item 1270).
VALUE_LABEL_ROLES: frozenset[str] = frozenset({"AXStaticText", "AXHeading", "AXGroup", "AXImage"})


@dataclass(frozen=True, slots=True)
class Point:
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class Rect:
    x: float
    y: float
    width: float
    height: float

    def center(self) -> Point:
        return Point(self.x + self.width / 2, self.y + self.height / 2)

    def contains(self, point: Point) -> bool:
        return self.x <= point.x < self.x + self.width and self.y <= point.y < self.y + self.height

    def intersects(self, other: "Rect") -> bool:
        return (
            self.x < other.x + other.width
            and other.x < self.x + self.width
            and self.y < other.y + other.height
            and other.y < self.y + self.height
        )

    def union(self, other: "Rect") -> "Rect":
        left: float = min(self.x, other.x)
        top: float = min(self.y, other.y)
        right: float = max(self.x + self.width, other.x + other.width)
        bottom: float = max(self.y + self.height, other.y + other.height)
        return Rect(left, top, right - left, bottom - top)


@dataclass(frozen=True, slots=True)
class DisplayInfo:
    display_id: int
    bounds: Rect
    main: bool


@dataclass(frozen=True, slots=True)
class WindowInfo:
    window_id: int
    pid: int
    owner: str
    title: str
    bounds: Rect
    layer: int
    alpha: float
    on_screen: bool


@dataclass(frozen=True, slots=True)
class AppInfo:
    pid: int
    name: str
    bundle_id: str | None
    bundle_path: str
    kind: AppKind
    frontmost: bool


@dataclass(frozen=True, slots=True)
class Permissions:
    accessibility: bool
    screen_recording: bool
    post_event: bool


@dataclass(frozen=True, slots=True)
class Node:
    """One element of an accessibility tree; ``ref`` is stable across snapshots while the element lives."""

    ref: int
    role: str
    subrole: str
    label: str
    value: str
    frame: Rect | None
    enabled: bool
    focused: bool
    selected: bool
    indent: int

    def secure(self) -> bool:
        return self.subrole == "AXSecureTextField"


@dataclass(frozen=True, slots=True)
class Snapshot:
    """The elements under some roots of one application, in reading order, with the live elements behind the refs."""

    pid: int
    nodes: tuple[Node, ...]
    elements: dict[int, AXElement]
    next_ref: int
    truncated: bool
    elapsed_ms: float
    skipped: dict[int, int]


class Frame(FrozenModel):
    """A screenshot together with the part of the screen it shows."""

    jpeg: bytes
    width: int
    height: int
    region_x: float
    region_y: float
    region_width: float
    region_height: float


class WindowView(FrozenModel):
    title: str
    x: int
    y: int
    width: int
    height: int
    on_screen: bool


class AppView(FrozenModel):
    """An application as the model sees it; ``name`` and the window titles come from the application."""

    pid: int
    name: str
    bundle_id: str | None
    frontmost: bool
    windows: tuple[WindowView, ...]


class SnapshotView(FrozenModel):
    """What the model is shown about an application: a view of its accessibility tree.

    ``heading`` (what the view covers, with the window title), ``body`` and ``notes`` come from the application.
    ``nodes`` counts the elements of the view, ``shown`` the lines of ``body``, ``omitted`` the lines left out to fit
    the budget and ``removed`` the elements of the previous view that are gone (delta views only).
    """

    app: AppView
    heading: str
    mode: Literal["full", "delta"]
    body: str
    nodes: int
    shown: int
    omitted: int
    removed: int
    truncated: bool
    notes: tuple[str, ...]


class ScreenText(FrozenModel):
    """A line of text read on a screenshot (item 701), at the centre of its box in the coordinates ``desktop_act``
    takes."""

    text: str
    x: int
    y: int


class ScreenshotView(FrozenModel):
    """A screenshot plus where it sits in model units: pixel (px, py) of the image is the coordinate
    (left + px / zoom, top + py / zoom). ``redacted`` windows (password managers, and Dot's own while its vault shows
    a secret) are blacked out."""

    image: bytes
    width: int
    height: int
    left: int
    top: int
    zoom: float
    pointer_x: int
    pointer_y: int
    frontmost: str
    redacted: int
    # The text on the picture with where to click it (item 701); empty when ``[desktop] read_screen_text`` is off.
    text_lines: tuple[ScreenText, ...] = ()
    # What was cut off a zoomed region that left the screen (item 744); empty when the region was whole on it.
    clipped: str = ""
    # The application whose window alone the picture shows, captured where it stands without coming to the front, and
    # the window's title (item 2659); both empty for the screen and a region of it.
    window_app: str = ""
    window_title: str = ""


class ActOutcome(FrozenModel):
    """The result of a batch: what each step did, why the batch stopped early (if it did) and the window afterwards.
    ``view_note`` says why there is no view (the window is gone, the application quit). ``waits_from`` is the step
    that was not sent, with those after it, because it would take the pointer or the keyboard while the owner is at the
    Mac (item 1890); ``owner_came_back`` says that a step of the batch had taken them before. ``route_note`` says that
    the steps that would go in the background took the Mac's own pointer and keyboard, as no background driver could be
    used, and why (item 2489)."""

    steps: tuple[StepReport, ...]
    stopped: str | None
    view: SnapshotView | None
    view_note: str | None
    waits_from: int | None = None
    owner_came_back: bool = False
    route_note: str | None = None


class OpenedApp(FrozenModel):
    """An application the session opened: where it is, and its window when it already has one."""

    app: AppView
    view: SnapshotView | None
    note: str | None


class TextRead(FrozenModel):
    """The text of one element; ``text`` comes from the application."""

    label: str
    text: str
    total_chars: int
    offset: int


def parse_ref(raw: str) -> int:
    """The numeric part of a ref such as ``a12``; raises ``ValueError`` for anything else."""
    match: re.Match[str] | None = _REF.match(raw.strip().lower())
    if match is None:
        raise ValueError(f"{raw!r} is not an element ref; refs look like a12 and come from desktop_snapshot")
    return int(match.group(1))


_POINTER_ACTIONS: frozenset[str] = frozenset({"click", "double_click", "right_click", "hover"})
_REF_ONLY_ACTIONS: frozenset[str] = frozenset({"press", "focus", "set_value"})
_TEXT_ACTIONS: frozenset[str] = frozenset({"set_value", "paste", "type", "activate"})
_TARGET_ACTIONS: frozenset[str] = _POINTER_ACTIONS | _REF_ONLY_ACTIONS | frozenset({"type", "scroll", "drag"})
_SIDE_EFFECT_ACTIONS: frozenset[str] = frozenset(
    {
        "click",
        "double_click",
        "right_click",
        "press",
        "focus",
        "set_value",
        "type",
        "paste",
        "key",
        "drag",
        "menu",
        "activate",
    }
)
# The steps that only put text into a field, move the view or wait (item 1146): they run on after a step whose check
# is not verified. Every other step acts on what the steps before it left (a press, a key, a menu item) and waits for
# a look.
_INDEPENDENT_ACTIONS: frozenset[str] = frozenset({"set_value", "type", "paste", "focus", "hover", "scroll", "wait"})
# The most characters of a text a step expects to see: a view of a window shows that much of a field's value.
EXPECT_VALUE_CHARS: int = 80


def presses_return(text: str) -> bool:
    """Whether typing ``text`` presses Return (item 2530): a line break of any kind, ``\\n``, ``\\r\\n`` or a bare
    ``\\r``, which Dot types as the Return key. The review that judges a typed text and the typing that sends it read
    a line break by this one test."""
    return "\n" in text or "\r" in text


_MARK_CATEGORIES: frozenset[str] = frozenset({"Mn", "Me", "Mc"})
_JOINER: str = "\u200d"


def _is_flag_half(character: str) -> bool:
    """Whether ``character`` is a regional indicator, two of which make one flag."""
    return 0x1F1E6 <= ord(character) <= 0x1F1FF


def _extends_unit(character: str, unit: str) -> bool:
    """Whether ``character`` belongs with ``unit``, the characters before it: a combining mark, a variation selector, a
    skin tone modifier, a part of an emoji sequence joined by a zero-width joiner, or the second half of a flag."""
    code: int = ord(character)
    return (
        unicodedata.category(character) in _MARK_CATEGORIES
        or 0xFE00 <= code <= 0xFE0F
        or 0x1F3FB <= code <= 0x1F3FF
        or character == _JOINER
        or unit[-1] == _JOINER
        or (len(unit) == 1 and _is_flag_half(unit) and _is_flag_half(character))
    )


def typed_units(text: str) -> tuple[str, ...]:
    """``text`` as the pieces that are typed with one key event each: a character together with the marks it carries,
    as the phone counts characters and one Delete takes them back."""
    units: list[str] = []
    for character in text:
        if units and _extends_unit(character, units[-1]):
            units[-1] += character
        else:
            units.append(character)
    return tuple(units)


def _check_required_target(action: StepAction, ref: str | None, x: float | None, y: float | None) -> None:
    has_point: bool = x is not None and y is not None
    if action in _POINTER_ACTIONS and ref is None and not has_point:
        raise ValueError(f"{action} needs a ref or both x and y")
    if action in _POINTER_ACTIONS and ref is not None and (x is not None or y is not None):
        raise ValueError(f"{action} takes a ref or x and y, not both")
    if action in _REF_ONLY_ACTIONS and ref is None:
        raise ValueError(f"{action} needs a ref")


def _check_required_inputs(
    action: StepAction,
    text: str | None,
    key: str | None,
    direction: str | None,
    path: Sequence[str] | None,
    seconds: float | None,
) -> None:
    if action in _TEXT_ACTIONS and not text:
        raise ValueError(f"{action} needs text")
    if action == "key" and not key:
        raise ValueError("key needs a key")
    if action == "scroll" and direction is None:
        raise ValueError("scroll needs a direction")
    if action == "menu" and not path:
        raise ValueError("menu needs a path")
    if action == "wait" and seconds is None:
        raise ValueError("wait needs seconds")


def _check_drag_endpoints(
    action: StepAction,
    ref: str | None,
    x: float | None,
    y: float | None,
    to_ref: str | None,
    to_x: float | None,
    to_y: float | None,
) -> None:
    if action != "drag":
        return
    if ref is None and (x is None or y is None):
        raise ValueError("drag needs a start ref or x and y")
    if to_ref is None and (to_x is None or to_y is None):
        raise ValueError("drag needs an end to_ref or to_x and to_y")


def _check_unused_fields(
    action: StepAction,
    *,
    ref: str | None,
    x: float | None,
    y: float | None,
    text: str | None,
    key: str | None,
    modifiers: Sequence[Modifier] | None,
    to_ref: str | None,
    to_x: float | None,
    to_y: float | None,
    direction: str | None,
    amount: int | None,
    path: Sequence[str] | None,
    seconds: float | None,
) -> None:
    checks: tuple[tuple[str, bool], ...] = (
        ("text", text is not None and action not in _TEXT_ACTIONS),
        ("key", key is not None and action != "key"),
        ("modifiers", modifiers is not None and action not in _POINTER_ACTIONS),
        ("to_*", (to_ref is not None or to_x is not None or to_y is not None) and action != "drag"),
        ("direction", direction is not None and action != "scroll"),
        ("amount", amount is not None and action != "scroll"),
        ("path", path is not None and action != "menu"),
        ("seconds", seconds is not None and action != "wait"),
    )
    unused: list[str] = [name for name, disallowed in checks if disallowed]
    if action == "paste":
        # A paste goes into the field its ref names, focused first, as a type does (``actions._paste``).
        if x is not None or y is not None:
            unused.append("x/y")
    elif (ref is not None or x is not None or y is not None) and action not in _TARGET_ACTIONS:
        unused.append("ref/x/y")
    if unused:
        raise ValueError(f"{action} does not use {', '.join(unused)}")


class Step(BaseModel):
    # One desktop step (no docstring: it would be the schema's description, which the model reads).

    model_config = ConfigDict(extra="forbid")

    action: StepAction = Field(
        description=(
            "click | double_click | right_click | hover | press (a button or menu item) | focus | "
            "set_value (replace a field's value, no keys: a form that checks or saves wants type; a slider: 0.7 "
            "or 70%) | type (key by key into the focused field) | paste (long text) | key | scroll | drag | menu (by "
            "path) | wait | activate (bring an app forward)."
        )
    )
    ref: str | None = None
    x: float | None = Field(default=None, description="Screen x, y in desktop_screenshot units, instead of a ref.")
    y: float | None = None
    text: str | None = Field(default=None, description="For type, paste, set_value; for activate, the application.")
    key: str | None = Field(
        default=None,
        description="For key: cmd+c, return, escape, f5 (modifiers cmd, shift, alt, ctrl, fn).",
    )
    modifiers: list[Literal["cmd", "shift", "alt", "ctrl", "fn"]] | None = Field(
        default=None, description='Held during a click, e.g. ["cmd"].'
    )
    to_ref: str | None = None
    to_x: float | None = Field(default=None, description="Where drag ends: screen x, y, instead of to_ref.")
    to_y: float | None = None
    direction: Literal["up", "down", "left", "right"] | None = Field(
        default=None, description="Which way scroll reveals more."
    )
    amount: int | None = Field(default=None, ge=1, le=20000, description="Scroll pixels (default 400).")
    path: list[str] | None = Field(default=None, description='For menu: ["File", "Save"].')
    seconds: float | None = Field(default=None, gt=0, le=10)
    expect_text: str | None = Field(
        default=None,
        min_length=EXPECT_MIN_CHARS,
        max_length=EXPECT_VALUE_CHARS,
        description=(
            "Exact words the window must show once this step is done: an element's name or value, not text you type. "
            "Unseen, the later steps are skipped."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _expect_is_of_a_step(cls, data: object) -> object:
        if isinstance(data, dict) and "expect" in data:
            raise ValueError("a step takes expect_text: exact words the window must show after it")
        return data

    @model_validator(mode="before")
    @classmethod
    def _plain_meaning(cls, data: object) -> object:
        """A step written as the model meant it, where that is plain (item 2694, as the browser's item 755): a
        ``click_at`` (the browser's name for a click at a point) is a click, and a key step that gives its key as
        ``text`` alone presses that key. Each failed the owner's batches whole."""
        if not isinstance(data, dict):
            return data
        action: object = data.get("action")
        if action == "click_at":
            return {**data, "action": "click"}
        if action == "key" and data.get("key") is None and isinstance(data.get("text"), str):
            return {key: value for key, value in data.items() if key != "text"} | {"key": data["text"]}
        return data

    @model_validator(mode="after")
    def _check_fields(self) -> Self:
        _check_required_target(self.action, self.ref, self.x, self.y)
        _check_required_inputs(self.action, self.text, self.key, self.direction, self.path, self.seconds)
        _check_drag_endpoints(self.action, self.ref, self.x, self.y, self.to_ref, self.to_x, self.to_y)
        _check_unused_fields(
            self.action,
            ref=self.ref,
            x=self.x,
            y=self.y,
            text=self.text,
            key=self.key,
            modifiers=self.modifiers,
            to_ref=self.to_ref,
            to_x=self.to_x,
            to_y=self.to_y,
            direction=self.direction,
            amount=self.amount,
            path=self.path,
            seconds=self.seconds,
        )
        return self

    def has_side_effects(self) -> bool:
        return self.action in _SIDE_EFFECT_ACTIONS

    def acts_on_what_was_left(self) -> bool:
        """Whether the step acts on what the steps before it left, so that it waits when one of their checks is not
        verified (item 1146): every step but one that only writes into a field, moves the view or waits; a text with
        a line break or a tab presses Return or Tab."""
        if self.action not in _INDEPENDENT_ACTIONS:
            return True
        return self.text is not None and self.action != "set_value" and (presses_return(self.text) or "\t" in self.text)
