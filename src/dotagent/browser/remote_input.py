"""What the owner does to a held run's page from the screen that shows it (item 470): pointer, wheel and key events,
each place given as a fraction of the picture, which the page's own size in CSS pixels turns into a point, so that the
cast's scaling and Chrome's zoom do not move it, and Back, Forward and Reload (item 4090). The owner acts here, not Dot:
the events pass no policy, and nothing of what is typed is kept, only how many clicks and scrolls there were and whether
anything was typed."""

import asyncio
from collections.abc import Sequence
from typing import Annotated, Literal
from urllib.parse import urldefrag

from playwright.async_api import CDPSession, Page
from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field

from dotagent.browser.types import Viewport
from dotagent.core.types import FrozenModel

type MouseButton = Literal["left", "right"]
# A modifier held around a press, by Playwright's name.
type Modifier = Literal["Shift", "Control", "Alt", "Meta"]
# What a press or a drag can leave down, to be let go of at the hold's end (item 479).
type Pressed = MouseButton | Modifier
# A place on the picture, from its left or top edge (0) to its right or bottom edge (1).
type Fraction = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
# How far one wheel event scrolls, in CSS pixels either way.
type WheelDelta = Annotated[float, Field(ge=-4000.0, le=4000.0, allow_inf_nan=False)]
type ClickCount = Annotated[int, Field(ge=1, le=3)]
# A key or a chord as Playwright names them: up to four modifiers, then one printable character or a named key
# ("Enter", "Backspace", "ArrowLeft", "F5", "Shift+Tab", "Meta+a").
KEY_PATTERN: str = r"^(?:(?:Shift|Control|Alt|Meta|ControlOrMeta)\+){0,4}(?:[!-~]|[A-Z][A-Za-z0-9]{1,15})$"
_KEY_CHARS: int = 32
_MODIFIERS: tuple[Modifier, ...] = ("Shift", "Control", "Alt", "Meta")
_TEXT_CHARS: int = 500
_BATCH_EVENTS: int = 64


class PointerMove(FrozenModel):
    kind: Literal["move"]
    x: Fraction
    y: Fraction


class PointerDown(FrozenModel):
    kind: Literal["down"]
    x: Fraction
    y: Fraction
    button: MouseButton
    clicks: ClickCount
    # Held down from the press until the release with the same modifiers.
    modifiers: tuple[Modifier, ...] = Field(default=(), max_length=4)


class PointerUp(FrozenModel):
    kind: Literal["up"]
    x: Fraction
    y: Fraction
    button: MouseButton
    clicks: ClickCount
    modifiers: tuple[Modifier, ...] = Field(default=(), max_length=4)


class Wheel(FrozenModel):
    kind: Literal["wheel"]
    x: Fraction
    y: Fraction
    dx: WheelDelta
    dy: WheelDelta


class KeyPress(FrozenModel):
    kind: Literal["key"]
    key: str = Field(max_length=_KEY_CHARS, pattern=KEY_PATTERN)


class TextInput(FrozenModel):
    kind: Literal["text"]
    text: str = Field(min_length=1, max_length=_TEXT_CHARS)


class Go(FrozenModel):
    """The browser's own Back, Forward or Reload (item 4090)."""

    kind: Literal["go"]
    to: Literal["back", "forward", "reload"]


# The pointer and the keyboard, which the sign-in window takes too (:mod:`dotagent.browser.sign_in`).
type InputEvent = Annotated[
    PointerMove | PointerDown | PointerUp | Wheel | KeyPress | TextInput, Field(discriminator="kind")
]
# What a held run's page takes.
type PageEvent = Annotated[
    PointerMove | PointerDown | PointerUp | Wheel | KeyPress | TextInput | Go, Field(discriminator="kind")
]


class InputBatch(FrozenModel):
    """The events the screen sends at once, in the order they happened."""

    events: list[PageEvent] = Field(min_length=1, max_length=_BATCH_EVENTS)


class InputResult(FrozenModel):
    """What the page took: how many events, and the page's address and size in CSS pixels at the time."""

    accepted: int
    url: str
    width: int
    height: int


class InputTally(FrozenModel):
    """What the owner did on the page during one hold, as counts only (item 470): presses of a button, wheel events,
    whether anything was typed, and the buttons and modifiers still down, which are let go once the hold is over (item
    479)."""

    clicks: int
    scrolls: int
    typed: bool
    down: frozenset[Pressed]


NO_INPUT: InputTally = InputTally(clicks=0, scrolls=0, typed=False, down=frozenset())


class ScreenHold:
    """One hold of a run whose page the owner may use from the screen (items 470 and 479), shared by the run's manager,
    which starts and ends it, and the browser session, which does its batches of input. It knows what the input did
    (``tally``: a batch is counted once it may begin, before the page is touched, since what is sent may be done), how
    many batches are being done now, and whether the hold is over: the run handed back, or ended. Nothing waits on it.
    Ending a hold marks it over, and no batch begins after; what the input left pressed is let go once, by the last of
    its batches to finish, or by the end itself when none is under way (:meth:`take_release`)."""

    def __init__(self, on_screen: bool) -> None:
        # Whether the hold began on the screen (Use it here) rather than on the Mac (Take over).
        self.on_screen: bool = on_screen
        self.tally: InputTally = NO_INPUT
        self.under_way: int = 0
        self.over: bool = False
        self._released: bool = False

    def begin(self, events: Sequence[PageEvent]) -> bool:
        """Whether a batch of ``events`` may be done now, the hold going on; one that may is counted."""
        if self.over:
            return False
        self.tally = tally_after(self.tally, events)
        return True

    def end(self) -> InputTally:
        """Mark the hold over: no batch begins after. Returns what its input did, the batches under way's included."""
        self.over = True
        return self.tally

    def take_release(self) -> frozenset[Pressed]:
        """What to let go of now, once: the buttons and modifiers the input left down, when the hold is over and none of
        its batches is under way. The first to ask then gets them, and nobody after it; none before."""
        if not self.over or self.under_way > 0 or self._released:
            return frozenset()
        self._released = True
        return self.tally.down


def viewport_point(x: float, y: float, viewport: Viewport) -> tuple[float, float]:
    """The point in CSS pixels of the page that the fractions ``x`` and ``y`` of its picture name."""
    return x * viewport.width, y * viewport.height


def tally_after(tally: InputTally, events: Sequence[PageEvent]) -> InputTally:
    """``tally`` with ``events`` counted in: a press is a click, a wheel event a scroll, a key or text is typing."""
    clicks: int = tally.clicks
    scrolls: int = tally.scrolls
    typed: bool = tally.typed
    down: set[Pressed] = set(tally.down)
    for event in events:
        match event:
            case PointerDown(button=button, modifiers=modifiers):
                clicks += 1
                down.add(button)
                down.update(modifiers)
            case PointerUp(button=button, modifiers=modifiers):
                down.discard(button)
                down.difference_update(modifiers)
            case Wheel():
                scrolls += 1
            case KeyPress() | TextInput():
                typed = True
            case PointerMove() | Go():
                pass
    return InputTally(clicks=clicks, scrolls=scrolls, typed=typed, down=frozenset(down))


def pressed_in(events: Sequence[PageEvent]) -> frozenset[Pressed]:
    """The buttons and modifiers the presses, releases and chords of ``events`` name: those a failed batch may have left
    down, as a page that hangs on a press does, and a chord with a key Playwright does not know."""
    held: set[Pressed] = set()
    for event in events:
        match event:
            case PointerDown(button=button, modifiers=modifiers) | PointerUp(button=button, modifiers=modifiers):
                held.update((button, *modifiers))
            case KeyPress(key=key):
                held.update(modifier for modifier in _MODIFIERS if modifier in key.split("+")[:-1])
                held.update(("Control", "Meta") if "ControlOrMeta" in key else ())
            case _:
                pass
    return frozenset(held)


def with_modifier(events: Sequence[PageEvent]) -> bool:
    """Whether ``events`` press anything with a modifier held, which opens a link in a tab of its own."""
    return any(one in _MODIFIERS for one in pressed_in(events))


async def _press(page: Page, viewport: Viewport, event: PointerDown) -> None:
    await page.mouse.move(*viewport_point(event.x, event.y, viewport))
    for modifier in event.modifiers:
        await page.keyboard.down(modifier)
    await page.mouse.down(button=event.button, click_count=event.clicks)


async def _release(page: Page, viewport: Viewport, event: PointerUp) -> None:
    await page.mouse.move(*viewport_point(event.x, event.y, viewport))
    await page.mouse.up(button=event.button, click_count=event.clicks)
    for modifier in reversed(event.modifiers):
        await page.keyboard.up(modifier)


async def dispatch(page: Page, viewport: Viewport, events: Sequence[PageEvent]) -> None:
    """Do ``events`` on ``page``, in order, as Playwright's mouse and keyboard do them (Chrome's own input events):
    each pointer event moves to its point first."""
    for event in events:
        match event:
            case PointerMove(x=x, y=y):
                await page.mouse.move(*viewport_point(x, y, viewport))
            case PointerDown():
                await _press(page, viewport, event)
            case PointerUp():
                await _release(page, viewport, event)
            case Wheel(x=x, y=y, dx=dx, dy=dy):
                await page.mouse.move(*viewport_point(x, y, viewport))
                await page.mouse.wheel(dx, dy)
            case KeyPress(key=key):
                await page.keyboard.press(key)
            case TextInput(text=text):
                await page.keyboard.insert_text(text)
            case Go(to=to):
                await _go(page, to)


# Writes the page's own address over itself in the tab's history. From then on Chrome asks for the page by that address,
# also when it was the answer of a form: what the form sent is forgotten. Its entry has a new id then, and the same one
# where the page kept it from happening. A page of no site (an error's, a file's) is asked for by its address anyway.
_FORGET_THE_FORM: str = """(() => {
  if (!location.protocol.startsWith("http")) return false;
  const entry = navigation.currentEntry.id;
  History.prototype.replaceState.call(history, history.state, "", location.href);
  return navigation.currentEntry.id !== entry;
})()"""
# How long the page may take to say it: one whose script hangs, or that shows a dialog, does not answer.
_FORGET_S: float = 1.0


class _HistoryEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    url: str


class _History(BaseModel):
    model_config = ConfigDict(extra="ignore")

    currentIndex: int
    entries: list[_HistoryEntry]


async def _go(page: Page, to: Literal["back", "forward", "reload"]) -> None:
    """Back, Forward or Reload as the browser's own buttons do them, not waiting for the page: a tap on a link does not
    wait either. Where there is nowhere to go, the blank page a tab starts on included, nothing happens. A page is
    always asked for again by its address, so that a form is not sent twice (item 554): Chrome would ask before it did,
    and this asks nobody."""
    cdp: CDPSession = await page.context.new_cdp_session(page)
    try:
        history: _History = _History.model_validate(await cdp.send("Page.getNavigationHistory"))
        if to == "reload":
            if await _forgets_the_form(cdp):
                await cdp.send("Page.reload")
            else:
                await cdp.send("Page.navigate", {"url": urldefrag(history.entries[history.currentIndex].url).url})
            return
        index: int = history.currentIndex + (-1 if to == "back" else 1)
        if 0 <= index < len(history.entries) and not history.entries[index].url.startswith("about:blank"):
            await cdp.send("Page.navigateToHistoryEntry", {"entryId": history.entries[index].id})
    finally:
        await cdp.detach()


async def _forgets_the_form(cdp: CDPSession) -> bool:
    """Whether the page forgot the form it may be the answer of (:data:`_FORGET_THE_FORM`), said in a world of Dot's
    own, where nothing the page changed counts."""
    try:
        async with asyncio.timeout(_FORGET_S):
            frame: str = (await cdp.send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
            world: int = (await cdp.send("Page.createIsolatedWorld", {"frameId": frame}))["executionContextId"]
            said = await cdp.send("Runtime.evaluate", {"expression": _FORGET_THE_FORM, "contextId": world})
    except (TimeoutError, PlaywrightError):
        return False
    return said["result"].get("value") is True


async def let_go(page: Page, pressed: frozenset[Pressed]) -> None:
    """Let go of ``pressed``, which a press from the screen left down when its release never came."""
    for one in sorted(pressed):
        match one:
            case "left" | "right":
                await page.mouse.up(button=one)
            case _:
                await page.keyboard.up(one)
