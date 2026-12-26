"""What the owner does to a held run's page from the screen that shows it (item 470): pointer, wheel and key events,
each place given as a fraction of the picture, which the page's own size in CSS pixels turns into a point, so that the
cast's scaling and Chrome's zoom do not move it, and Back, Forward and Reload (item 4090). The owner acts here, not Dot:
the events pass no policy, and nothing of what is typed is kept, only how many clicks and scrolls there were and whether
anything was typed.

The hold knows which field of the page took the characters typed last, and how many, so that a correction of them
erases nothing else (item 4175)."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal
from urllib.parse import urldefrag

from playwright.async_api import CDPSession, ElementHandle, Frame, Page
from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field

from dotagent.browser.driver import BackStep, BackStillLoading, NoEarlierPage, go_back
from dotagent.browser.types import Viewport
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.desktop.types import typed_units

_log = get_logger("dotagent.browser.remote_input")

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
_ERASED_LIMIT: int = 100_000
# The keys that erase one character; with another modifier Backspace erases more.
_ERASES_ONE: frozenset[str] = frozenset({"Backspace", "Shift+Backspace"})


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


class Correction(FrozenModel):
    """Words that were typed are other words now (item 4175): ``erased`` characters back and then ``text``, taken only
    in the field those words went to. A text over one event's limit goes on in further ones that erase nothing."""

    kind: Literal["correct"]
    erased: int = Field(ge=0, le=_ERASED_LIMIT)
    text: str = Field(max_length=_TEXT_CHARS)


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
    PointerMove | PointerDown | PointerUp | Wheel | KeyPress | TextInput | Correction | Go, Field(discriminator="kind")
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
    # This Mac takes ``correct`` events (item 4175), which a phone sends to no Mac that has not said so.
    corrects: Literal[True] = True
    # What stood behind a step back was left out, as the page gone back to had not come: a phone drops what it still has
    # waiting too, which was tapped on the page being left (item 4205).
    left_out: bool = False


@dataclass(frozen=True, slots=True)
class FieldWords:
    """The characters typed last, one after another into one field of a page."""

    page: Page
    field: ElementHandle
    count: int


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
        # What a correction may take back, until anything else moves the caret.
        self.words: FieldWords | None = None
        self.typing_blocked: bool = False
        # Whether the batch done last left out what stood behind its step back.
        self.left_out: bool = False
        self.over: bool = False
        self._released: bool = False

    def begin(self, events: Sequence[PageEvent]) -> bool:
        """Whether a batch of ``events`` may be done now, the hold going on; one that may is counted."""
        if self.over:
            return False
        self.tally = tally_after(self.tally, events)
        self.left_out = False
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
            case KeyPress() | TextInput() | Correction():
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


# The element of a document that has the keyboard, through the shadow roots the page leaves open.
_FOCUSED: str = """() => {
  let at = document.activeElement;
  while (at?.shadowRoot?.activeElement) at = at.shadowRoot.activeElement;
  return at;
}"""
# Whether an element has the keyboard, asked of its own document: a frame's has no focus while another document's has.
_HAS_THE_KEYBOARD: str = """(field) => {
  let at = document.activeElement;
  while (at?.shadowRoot?.activeElement) at = at.shadowRoot.activeElement;
  return at === field && document.hasFocus();
}"""


async def _focused_field(page: Page) -> ElementHandle | None:
    """The element that takes what is typed on ``page`` now, followed into its frames; ``None`` when it cannot be
    told, as while the page loads another document."""
    frame: Frame = page.main_frame
    try:
        while True:
            element: ElementHandle | None = (await frame.evaluate_handle(_FOCUSED)).as_element()
            if element is None:
                return None
            inner: Frame | None = await element.content_frame()
            if inner is None:
                return element
            frame = inner
    except PlaywrightError as error:
        _log.warning("screen_input_field_unread", error_type=type(error).__name__)
        return None


async def _still_in(page: Page, words: FieldWords) -> bool:
    """Whether the field that took ``words`` is the one that has the keyboard, in the tab that is in front."""
    if words.page is not page:
        return False
    try:
        return await words.field.evaluate(_HAS_THE_KEYBOARD) is True
    except PlaywrightError as error:  # most often its document is gone
        _log.warning("screen_input_field_lost", error_type=type(error).__name__)
        return False


async def _type(page: Page, hold: ScreenHold, text: str) -> None:
    """Type ``text``, and keep which field took it. One letter after another into one field asks the page one thing."""
    words, hold.words = hold.words, None
    if words is not None and await _still_in(page, words):
        await page.keyboard.insert_text(text)
        hold.words = FieldWords(page, words.field, words.count + len(typed_units(text)))
        return
    if words is not None:
        await words.field.dispose()
    field: ElementHandle | None = await _focused_field(page)
    await page.keyboard.insert_text(text)
    if field is not None:
        hold.words = FieldWords(page, field, len(typed_units(text)))


async def _correct(page: Page, hold: ScreenHold, correction: Correction) -> bool:
    """Take back and type what ``correction`` says, when the field that took the words has the keyboard and as many of
    them went there; whether it was done. Nothing of it is done otherwise."""
    words, hold.words = hold.words, None
    if words is None or correction.erased > words.count or not await _still_in(page, words):
        return False
    for _ in range(correction.erased):
        await page.keyboard.press("Backspace")
    if correction.text:
        await page.keyboard.insert_text(correction.text)
    hold.words = FieldWords(page, words.field, words.count - correction.erased + len(typed_units(correction.text)))
    return True


async def _key(page: Page, hold: ScreenHold, key: str) -> None:
    words, hold.words = hold.words, None  # any other key may move the caret
    if words is not None and key in _ERASES_ONE and await _still_in(page, words):
        hold.words = FieldWords(page, words.field, max(words.count - 1, 0))
    await page.keyboard.press(key)


async def _keyboard(page: Page, hold: ScreenHold, event: KeyPress | TextInput | Correction) -> bool:
    if hold.typing_blocked:
        return False
    match event:
        case KeyPress(key=key):
            await _key(page, hold, key)
        case TextInput(text=text):
            await _type(page, hold, text)
        case Correction():
            hold.typing_blocked = not await _correct(page, hold, event)
            return not hold.typing_blocked
    return True


async def dispatch(page: Page, viewport: Viewport, events: Sequence[PageEvent], hold: ScreenHold) -> bool:
    """Do ``events`` on ``page``, in order, as Playwright's mouse and keyboard do them (Chrome's own input events):
    each pointer event moves to its point first. Whether every keyboard event was taken. Once a correction is refused,
    leave later keyboard events out until a pointer press in a later batch is accepted. What stands behind a step back
    is done on the page gone back to, or not at all (item 4205)."""
    corrected: bool = True
    for at, event in enumerate(events):
        match event:
            case PointerMove(x=x, y=y):
                await page.mouse.move(*viewport_point(x, y, viewport))
            case PointerDown():
                hold.words = None  # a press puts the caret elsewhere
                await _press(page, viewport, event)
                # A press already in the refused batch does not resume typing.
                if corrected:
                    hold.typing_blocked = False
            case PointerUp():
                await _release(page, viewport, event)
            case Wheel(x=x, y=y, dx=dx, dy=dy):
                await page.mouse.move(*viewport_point(x, y, viewport))
                await page.mouse.wheel(dx, dy)
            case KeyPress() | TextInput() | Correction():
                corrected = await _keyboard(page, hold, event) and corrected
            case Go(to=to):
                hold.words = None
                if not await _go(page, to) or hold.over:
                    hold.left_out = True
                    await let_go(page, pressed_in(events[at:]))
                    break
    return corrected


# How long a step back from the screen waits for what it goes to: the phone's next input waits as long.
BACK_S: float = 3.0


async def _back(page: Page) -> bool:
    """One step back, as a run takes it (:func:`~dotagent.browser.driver.go_back`, item 4205): from where the tab
    stands as it runs, so that an entry the page adds meanwhile is not skipped over. Whether the tab stands where the
    owner asked for, its page begun. One that has not come in :data:`BACK_S` is theirs to watch and no error, since an
    error asks for a second tap, which goes back twice. One whose earlier page answers with nothing to show or a
    download stays on the page the owner asked to leave (item 4285). Where there is nowhere to go, nothing happens."""
    try:
        step: BackStep = await go_back(page, round(BACK_S * 1000))
    except NoEarlierPage:
        return True
    except BackStillLoading:
        _log.info("browser_owner_back_still_loading")
        return False
    if step.moved == "stayed":
        _log.info("browser_owner_back_stayed", why=step.why)
        return False
    return True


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


async def _go(page: Page, to: Literal["back", "forward", "reload"]) -> bool:
    """Back, Forward or Reload as the browser's own buttons do them; whether what stands behind it in its batch may be
    done. Forward and Reload do not wait for the page, as a tap on a link does not either. Where there is nowhere to go,
    nothing happens."""
    if to == "back":
        return await _back(page)
    await _forward_or_reload(page, to)
    return True


async def _forward_or_reload(page: Page, to: Literal["forward", "reload"]) -> None:
    """A page is always asked for again by its address, so that a form is not sent twice (item 554): Chrome would ask
    before it did, and this asks nobody."""
    cdp: CDPSession = await page.context.new_cdp_session(page)
    try:
        history: _History = _History.model_validate(await cdp.send("Page.getNavigationHistory"))
        if to == "reload":
            if await _forgets_the_form(cdp):
                await cdp.send("Page.reload")
            else:
                await cdp.send("Page.navigate", {"url": urldefrag(history.entries[history.currentIndex].url).url})
            return
        index: int = history.currentIndex + 1
        if index < len(history.entries) and not history.entries[index].url.startswith("about:blank"):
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
