"""A pointer that travels to where it presses (item 4071).

A press used to put the pointer on its pixel in one jump. Now it comes from a little way off over 8 to 12 ``mouseMoved``
events, each an ``Input.dispatchMouseEvent`` of its own, on a path that bends and shakes a little, as a hand's does.

Chrome's screencast draws no pointer, so whoever watches a tab is told of it (item 4418): :func:`watched` hears where
the pointer goes and where it presses. A tab nobody watches waits for nothing.
"""

import asyncio
import contextlib
import math
import random
from collections.abc import Callable, Iterator
from weakref import WeakKeyDictionary

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from dotagent.core.logs import get_logger

_log = get_logger(__name__)

Point = tuple[float, float]

_LEAST_POINTS: int = 8
_MOST_POINTS: int = 12
# How far from its target a path starts that has no start of its own.
_AWAY_PX: tuple[float, float] = (60.0, 180.0)
# How far a point may sit off the path, and how far the path bends to one side at most, as a share of its length.
_SHAKE_PX: float = 1.5
_BEND: float = 0.12
_MOST_BEND_PX: float = 25.0
_BETWEEN_S: tuple[float, float] = (0.008, 0.022)
_HELD_MS: tuple[float, float] = (45.0, 110.0)
# How long a move may take to be answered: an ordinary one takes some milliseconds.
_ANSWER_S: float = 2.0
# How long a watched pointer is on its way before the step goes on: the phone's glide (``CastPicture``), as short as an
# eye still follows.
GLIDE_S: float = 0.16

# Who watches a page, told the point and whether it is pressed; answers whether the point is in the picture it shows.
type Watcher = Callable[[float, float, bool], bool]
_watchers: WeakKeyDictionary[Page, list[Watcher]] = WeakKeyDictionary()
# Where the pointer of a watched page was brought for the step at hand (:func:`aim_at`).
_aimed: WeakKeyDictionary[Page, Point] = WeakKeyDictionary()


@contextlib.contextmanager
def watched(page: Page, watcher: Watcher) -> Iterator[None]:
    """Tell ``watcher`` where the pointer goes in ``page`` for as long as the block lasts."""
    _watchers.setdefault(page, []).append(watcher)
    try:
        yield
    finally:
        _watchers[page].remove(watcher)


def is_watched(page: Page) -> bool:
    return bool(_watchers.get(page))


def tell(page: Page, x: float, y: float, click: bool) -> bool:
    """Tell who watches ``page`` that the pointer goes to ``x``, ``y``, and presses there when ``click``; whether
    anybody sees that point."""
    return any([watcher(x, y, click) for watcher in tuple(_watchers.get(page, ()))])


def aim_at(page: Page, x: float, y: float) -> bool:
    """Bring the shown pointer of ``page`` to what the step at hand acts on; whether anybody sees that point."""
    seen: bool = tell(page, x, y, click=False)
    if seen:
        _aimed[page] = (x, y)
    return seen


def forget_aim(page: Page) -> None:
    _aimed.pop(page, None)


def press_aimed(page: Page) -> None:
    """Show the press where the pointer was brought (:func:`aim_at`), if it was. The page is asked nothing: this comes
    after the last look a payment or an approval was judged by."""
    at: Point | None = _aimed.pop(page, None)
    if at is not None:
        tell(page, *at, click=True)


def path(start: Point, end: Point, count: int) -> list[Point]:
    """``count`` points from ``start`` to exactly ``end``: slow at both ends, bent to one side, each but the last shaken
    by up to :data:`_SHAKE_PX`. None lies left of or above the page."""
    (x0, y0), (x1, y1) = start, end
    length: float = math.hypot(x1 - x0, y1 - y0)
    bend: float = max(-_MOST_BEND_PX, min(_MOST_BEND_PX, random.uniform(-_BEND, _BEND) * length))
    # The unit normal of the straight line: the side the path bends to.
    nx, ny = (-(y1 - y0) / length, (x1 - x0) / length) if length else (0.0, 0.0)
    points: list[Point] = []
    for step in range(1, count):
        share: float = step / count
        eased: float = share * share * (3 - 2 * share)
        aside: float = bend * math.sin(math.pi * eased)
        x: float = x0 + (x1 - x0) * eased + nx * aside + random.uniform(-_SHAKE_PX, _SHAKE_PX)
        y: float = y0 + (y1 - y0) * eased + ny * aside + random.uniform(-_SHAKE_PX, _SHAKE_PX)
        points.append((max(0.0, x), max(0.0, y)))
    points.append(end)
    return points


def _near(end: Point) -> Point:
    angle: float = random.uniform(0.0, 2 * math.pi)
    away: float = random.uniform(*_AWAY_PX)
    return (max(0.0, end[0] + away * math.cos(angle)), max(0.0, end[1] + away * math.sin(angle)))


async def move(page: Page, x: float, y: float) -> None:
    """Move the pointer to ``x``, ``y``. Chrome may never answer a move that reaches a frame as the page takes it away,
    while the moves and presses after it work as ever (issue #3868): so the answer is waited for no longer than
    :data:`_ANSWER_S`."""
    try:
        await asyncio.wait_for(page.mouse.move(x, y), _ANSWER_S)
    except TimeoutError:
        _log.info("pointer_move_unanswered", waited_s=_ANSWER_S)


async def glide(page: Page, start: Point, end: Point) -> None:
    """Move the pointer from ``start`` to ``end`` over :func:`path`."""
    tell(page, *end, click=False)
    for x, y in path(start, end, random.randint(_LEAST_POINTS, _MOST_POINTS)):
        await move(page, x, y)
        await asyncio.sleep(random.uniform(*_BETWEEN_S))


async def approach(page: Page, x: float, y: float) -> None:
    """Bring the pointer to ``x``, ``y`` from a little way off."""
    await glide(page, _near((x, y)), (x, y))


async def click(page: Page, x: float, y: float) -> None:
    """Click the pixel the pointer was brought to, the button held for as long as a finger holds it."""
    tell(page, x, y, click=True)
    await page.mouse.click(x, y, delay=random.uniform(*_HELD_MS))


async def press_at(page: Page, x: float, y: float) -> None:
    """:func:`approach` the pixel and :func:`click` it."""
    await approach(page, x, y)
    await click(page, x, y)


async def drag(page: Page, start: Point, end: Point) -> None:
    """:func:`approach` ``start``, hold the button, :func:`glide` to ``end`` and let go; the button is let go also when
    the move fails, whose error is the one raised."""
    await approach(page, *start)
    await page.mouse.down()
    try:
        await glide(page, start, end)
    except BaseException:
        with contextlib.suppress(PlaywrightError):
            await page.mouse.up()
        raise
    await page.mouse.up()
