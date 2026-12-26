"""Which frames count as never resting, and when their line is shown (item 4265).

The page is a stand-in: a heavy page with no restless frame is read with one snapshot at today's limit, a hash
change in a frame is not a new document, and the naming line shows in a full view always and in a change view only
when it is new.
"""

import time
from dataclasses import dataclass, field
from pathlib import Path

from playwright.async_api import Error as PlaywrightError

from dotagent.browser.driver import capture_page, element_now
from dotagent.browser.pages import DownloadLimits, Tab, attach_handlers
from dotagent.browser.session import _unread_notes

_WHOLE: str = '- heading "Heavy" [ref=e1] [box=0,0,100,20]\n'


@dataclass
class _Frame:
    url: str


@dataclass
class _Page:
    url: str = "https://heavy.example/"
    frames: list[_Frame] = field(default_factory=list)
    asked: list[float] = field(default_factory=list)
    handlers: dict[str, object] = field(default_factory=dict)

    @property
    def main_frame(self) -> _Frame:
        return self.frames[0]

    def on(self, event: str, handler: object) -> None:
        self.handlers[event] = handler

    async def aria_snapshot(self, mode: str, boxes: bool, **options: float) -> str:
        self.asked.append(options["timeout"])
        return _WHOLE


async def test_a_heavy_page_with_no_restless_frame_is_read_once_at_todays_limit() -> None:
    page: _Page = _Page(frames=[_Frame("https://heavy.example/"), _Frame("https://ads.example/")])
    read = await capture_page(page, 8000, True, False, (), {})  # type: ignore[arg-type]
    assert page.asked == [8000]
    assert read.unread == ()


def test_a_hash_change_is_not_a_document_replacement(tmp_path: Path) -> None:
    page: _Page = _Page(frames=[_Frame("https://heavy.example/")])
    tab: Tab = Tab(page=page)  # type: ignore[arg-type]
    attach_handlers(tab, tmp_path, DownloadLimits())
    navigated = page.handlers["framenavigated"]
    frame: _Frame = _Frame("about:srcdoc")
    for url in ("about:srcdoc", "about:srcdoc#x", "about:srcdoc#y"):
        frame.url = url
        navigated(frame)  # type: ignore[operator]
    assert len(tab.frame_navs[id(frame)]) == 1
    frame.url = "about:srcdoc#y"
    navigated(frame)  # type: ignore[operator]
    assert len(tab.frame_navs[id(frame)]) == 2


def test_the_naming_line_shows_in_full_always_and_in_a_change_only_when_new() -> None:
    line: tuple[str, ...] = ("a frame here keeps reloading: not read",)
    assert _unread_notes("full", line, line) == line
    assert _unread_notes("delta", line, ()) == line
    assert _unread_notes("delta", line, line) == ()
    assert _unread_notes("delta", (), line) == ()


def test_a_route_an_http_frame_writes_itself_is_not_a_new_document(tmp_path: Path) -> None:
    page: _Page = _Page(frames=[_Frame("https://heavy.example/")])
    tab: Tab = Tab(page=page)  # type: ignore[arg-type]
    attach_handlers(tab, tmp_path, DownloadLimits())
    navigated = page.handlers["framenavigated"]
    frame: _Frame = _Frame("https://app.example/")
    navigated(frame)  # type: ignore[operator]
    for n in range(5):  # pushState/replaceState: framenavigated, but no navigation request was seen
        frame.url = f"https://app.example/route/{n}"
        navigated(frame)  # type: ignore[operator]
    assert len(tab.frame_navs.get(id(frame), ())) == 0
    tab.frame_nav_seen.add(id(frame))  # a navigation request of this frame was seen
    frame.url = "https://app.example/next"
    navigated(frame)  # type: ignore[operator]
    assert len(tab.frame_navs[id(frame)]) == 1
    frame.url = "data://[,hi"  # an address that does not parse, which a page may write, is counted and raises nothing
    navigated(frame)  # type: ignore[operator]
    assert len(tab.frame_navs[id(frame)]) == 2


@dataclass
class _Handle:
    async def bounding_box(self) -> dict[str, float]:
        return {"x": 0, "y": 0, "width": 300, "height": 100}


@dataclass
class _RestlessFrame(_Frame):
    async def frame_element(self) -> _Handle:
        return _Handle()


@dataclass
class _ElementHandle:
    owner: _Frame

    async def owner_frame(self) -> _Frame:
        return self.owner


@dataclass
class _Locator:
    handle: _ElementHandle

    async def element_handles(self) -> list[_ElementHandle]:
        return [self.handle]


@dataclass
class _ApprovedPage(_Page):
    heavy: bool = False

    def locator(self, selector: str) -> _Locator:
        # ``f1e1`` stands in the page's own (numbered) frame, ``f1e3`` in the restless one (item 4292).
        return _Locator(_ElementHandle(self.frames[0] if selector.endswith("f1e1") else self.frames[1]))

    async def aria_snapshot(self, mode: str, boxes: bool, **options: float) -> str:
        self.asked.append(options["timeout"])
        if self.heavy and options["timeout"] == 1000:
            raise PlaywrightError("Timeout 1000ms exceeded")
        return (
            '- button "target" [ref=f1e1] [box=0,0,80,20]\n'
            "- iframe [ref=e2] [box=0,30,300,100]:\n"
            '  - button "ad" [ref=f1e3] [box=0,30,50,20]\n'
        )


async def test_an_approved_element_does_not_wait_for_a_restless_frame_and_one_inside_is_read_as_before() -> None:
    restless: _RestlessFrame = _RestlessFrame("about:srcdoc")
    page: _ApprovedPage = _ApprovedPage(frames=[_Frame("https://heavy.example/"), restless])
    navs: dict[int, list[float]] = {id(restless): [time.monotonic()] * 5}
    now = await element_now(page, "f1e1", 8000, navs)  # type: ignore[arg-type]
    assert now is not None and (now.role, now.name) == ("button", "target")
    # A payment the owner said yes to may stand in that very frame: it is read at the whole limit, never refused for it.
    inside = await element_now(page, "f1e3", 8000, navs)  # type: ignore[arg-type]
    assert inside is not None and (inside.role, inside.name) == ("button", "ad")
    assert page.asked == [1000, 8000]


async def test_a_page_too_heavy_for_the_second_is_read_whole_rather_than_the_approved_step_refused() -> None:
    restless: _RestlessFrame = _RestlessFrame("about:srcdoc")
    page: _ApprovedPage = _ApprovedPage(frames=[_Frame("https://heavy.example/"), restless], heavy=True)
    navs: dict[int, list[float]] = {id(restless): [time.monotonic()] * 5}
    now = await element_now(page, "f1e1", 8000, navs)  # type: ignore[arg-type]
    assert now is not None and (now.role, now.name) == ("button", "target")
    assert page.asked == [1000, 16000]
