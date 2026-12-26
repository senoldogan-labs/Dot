"""What a press would land on in a frame the tab's last view left out (item 4284).

A step is judged by the line its element has in the last view. A view can come back without a frame (it was still
loading, or kept reloading), while the refs of an earlier view and the pixels of a screenshot still press what the
frame holds. That frame is read then, alone and as every view reads it, so a press in it is judged as it would be had
the view shown it. An element whose role and name did not change keeps its ref (:func:`~dotagent.browser.driver
.element_now`), and the refs of the page's other frames stay as they are."""

import asyncio
import re

from playwright.async_api import ElementHandle, Frame, Page
from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict

from dotagent.browser.safety import parse_element
from dotagent.browser.snapshot import (
    SnapshotLine,
    controls_near,
    fold_options,
    line_for_ref,
    parse_snapshot,
    refs_at_point,
)
from dotagent.policy.elements import Element

# How long the frame may take to be read: an ordinary one takes some milliseconds, and one whose script is at work
# answers once that is over.
_ASK_S: float = 2.0
# How many frames inside frames a pixel is followed through.
_DEEPEST: int = 6
_REF: re.Pattern[str] = re.compile(r"(?:f\d+)?e\d+")
# Playwright's words for a ref whose frame is gone or holds another document: it presses nothing.
_GONE: str = "Invalid frame in aria-ref selector"

# The frame's element on top at a pixel of a document, through its open shadow roots; nothing where another is.
_FRAME_AT: str = """([x, y]) => {
  let element = document.elementFromPoint(x, y);
  while (element && element.shadowRoot) {
    const inside = element.shadowRoot.elementFromPoint(x, y);
    if (!inside || inside === element) break;
    element = inside;
  }
  return element && ["iframe", "frame"].includes(element.localName) ? element : null;
}"""

# A pixel of the document that holds a frame's element, as a pixel of the frame's own: past its border and padding, and
# as much larger or smaller as the page draws it. Nothing for a frame the page turns or mirrors.
_INSIDE_FRAME: str = """(frame, [x, y]) => {
  for (let node = frame; node; node = node.parentElement || (node.getRootNode() || {}).host) {
    const style = getComputedStyle(node), drawn = new DOMMatrix(style.transform);
    const turned = !drawn.is2D || drawn.b || drawn.c || drawn.a <= 0 || drawn.d <= 0;
    if (turned || (style.rotate || "none") !== "none" || String(style.scale || "").includes("-")) return null;
  }
  const box = frame.getBoundingClientRect(), style = getComputedStyle(frame);
  const across = box.width / (frame.offsetWidth || box.width || 1);
  const down = box.height / (frame.offsetHeight || box.height || 1);
  return [
    (x - box.left) / across - frame.clientLeft - parseFloat(style.paddingLeft),
    (y - box.top) / down - frame.clientTop - parseFloat(style.paddingTop),
  ];
}"""


class PressUnknown(Exception):
    """The frame could not be read: it is loading, reloading or at work, or the page turns it around."""


class UnderPress(BaseModel):
    """What stands under a press: the elements it may land on, and the buttons Enter in the first of them may press."""

    model_config = ConfigDict(frozen=True)

    elements: tuple[Element, ...]
    beside: tuple[Element, ...]


async def _read(frame: Frame) -> tuple[SnapshotLine, ...]:
    raw: str = await frame.locator(":root").aria_snapshot(mode="ai", boxes=True, timeout=_ASK_S * 1000)
    return fold_options(parse_snapshot(raw))


def _elements(lines: tuple[SnapshotLine, ...], refs: tuple[str, ...]) -> tuple[Element, ...]:
    found: list[str | None] = [line_for_ref(lines, ref) for ref in refs]
    return tuple(element for line in found if line is not None and (element := parse_element(line)) is not None)


async def _ref_in_its_frame(page: Page, ref: str) -> UnderPress | None:
    handles: list[ElementHandle] = await page.locator(f"aria-ref={ref}").element_handles()
    frame: Frame | None = await handles[0].owner_frame() if handles else None
    if frame is None:
        return None
    lines: tuple[SnapshotLine, ...] = await _read(frame)
    beside: list[Element | None] = [parse_element(line) for line in controls_near(lines, ref)]
    return UnderPress(
        elements=_elements(lines, (ref,)), beside=tuple(element for element in beside if element is not None)
    )


async def _pixel_in_its_frame(page: Page, x: float, y: float) -> UnderPress | None:
    frame: Frame = page.main_frame
    for _ in range(_DEEPEST):
        holder: ElementHandle | None = (await frame.evaluate_handle(_FRAME_AT, [x, y])).as_element()
        inside: Frame | None = await holder.content_frame() if holder is not None else None
        if holder is None or inside is None:
            break
        there: tuple[float, float] | None = await holder.evaluate(_INSIDE_FRAME, [x, y])
        if there is None:
            raise PressUnknown("the page turns the frame around")
        frame, (x, y) = inside, there
    if frame is page.main_frame:
        return None
    lines: tuple[SnapshotLine, ...] = await _read(frame)
    return UnderPress(elements=_elements(lines, refs_at_point(lines, x, y)), beside=())


async def under_press(page: Page, where: str | tuple[float, float]) -> UnderPress | None:
    """What a press of the ref ``where``, or at that pixel of the page's window, lands on in the frame that holds it;
    ``None`` when a ref names nothing now or no frame is on top at the pixel."""
    if isinstance(where, str) and _REF.fullmatch(where) is None:
        return None
    try:
        async with asyncio.timeout(_ASK_S):
            return await (
                _ref_in_its_frame(page, where) if isinstance(where, str) else _pixel_in_its_frame(page, *where)
            )
    except TimeoutError as error:
        raise PressUnknown("the frame did not answer in time") from error
    except PlaywrightError as error:
        if isinstance(where, str) and _GONE in str(error):
            return None
        raise PressUnknown(str(error)) from error
