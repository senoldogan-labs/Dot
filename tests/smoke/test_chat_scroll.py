"""The composer stands at the foot of what is seen while the conversation scrolls under it (item 374): on a wide window
the dock sticks to the window's foot and the page scrolls; on a phone the conversation alone scrolls between the top bar
and the dock; neither scrolls sideways. A real server on a scripted model, wide, dark and on a phone, light."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "chat-scroll-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_GOAL: str = "Write a long answer about the sea."
_ANSWER: str = "\n\n".join(
    f"Paragraph {index}: the sea keeps its own time, and the shore answers a little later every century."
    for index in range(40)
)
_RUN_WAIT_S: float = 30.0
_ASK_GOAL: str = "Pick a colour"


def _script() -> list[ScriptedTurn]:
    return [
        ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": _ANSWER, "success": True}),))
    ]


class _ByGoal:
    """The scripted model: a long answer to every goal but the one that asks the owner a question, whose run waits."""

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        # A run in a chat reads the chat's earlier words too, so its own goal is looked for in every user message.
        words: str = "\n".join(message.content for message in request.messages if message.role == "user")
        if _ASK_GOAL in words:
            ask: ScriptedTurn = ScriptedTurn(
                text="",
                calls=(ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": "Which colour?", "wait": True}),),
            )
            return await ScriptedProvider(_PROVIDER, [ask]).complete(request, sink)
        return await ScriptedProvider(_PROVIDER, _script()).complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await ScriptedProvider(_PROVIDER, ()).model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await ScriptedProvider(_PROVIDER, ()).list_models()

    async def aclose(self) -> None:
        return None


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]"
        f'\ngoal_mode = false\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n'
        f'review = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, _ByGoal())
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def served(runtime: Runtime) -> AsyncIterator[tuple[RunManager, str]]:
    manager: RunManager = RunManager(runtime)
    try:
        stopping: asyncio.Event = asyncio.Event()
        listener = bind_listener("127.0.0.1", 0)
        port: int = listener.getsockname()[1]
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=port,
            started_at=time.time(),
            stopping=stopping,
        )
        server: DotServer = DotServer(serving_config(create_app(context)), stopping)
        serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(0.05)
        try:
            yield manager, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()


async def _page(
    browser: Browser, address: str, run_id: str, width: int, scheme: Literal["light", "dark"]
) -> tuple[Page, list[str]]:
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    context: BrowserContext = await browser.new_context(
        viewport={"width": width, "height": 900}, color_scheme=scheme, reduced_motion="reduce"
    )
    page: Page = await context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
    await page.goto(ui_url(host, port, TOKEN))
    await page.goto(f"{address}/#/runs/{run_id}")
    await page.wait_for_selector(".run-main", timeout=15000)
    await page.wait_for_timeout(600)
    return page, errors


_FACTS: str = """() => {
  const main = document.querySelector('.run-main');
  const thread = document.querySelector('.run-thread');
  const dock = document.querySelector('.dock');
  const style = (node) => node ? getComputedStyle(node) : null;
  const box = dock ? dock.getBoundingClientRect() : null;
  return {
    mainOverflowY: style(main)?.overflowY,
    threadOverflowY: style(thread)?.overflowY,
    dockPosition: style(dock)?.position,
    dockTop: box ? Math.round(box.top) : null,
    dockBottom: box ? Math.round(box.bottom) : null,
    threadScrollable: thread ? thread.scrollHeight - thread.clientHeight : 0,
    threadScrollTop: thread ? Math.round(thread.scrollTop) : 0,
    scrollY: Math.round(window.scrollY),
    sideways: document.documentElement.scrollWidth - window.innerWidth,
    threadSideways: thread ? thread.scrollWidth - thread.clientWidth : 0,
    dockBackground: style(dock)?.backgroundImage,
    glass: style(document.querySelector('.composer'))?.backdropFilter,
    threadPaddingBottom: thread ? Math.round(parseFloat(getComputedStyle(thread).paddingBottom)) : 0,
    dockHeight: box ? Math.round(box.height) : 0,
    composerTop: Math.round(document.querySelector('.composer')?.getBoundingClientRect().top ?? 0),
    answerBottom: Math.round(document.querySelector('.answer')?.getBoundingClientRect().bottom ?? 0),
  };
}"""


async def test_the_composer_stands_at_the_foot_of_what_is_seen_while_the_conversation_scrolls(
    runtime: Runtime, served: tuple[RunManager, str], tmp_path: Path
) -> None:
    manager, address = served
    run: RunRecord = await manager.start(
        _GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        assert (await manager.wait(run.id)).status == "done"
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            wide, wide_errors = await _page(browser, address, run.id, 1280, "dark")
            facts = await wide.evaluate(_FACTS)
            assert facts["dockPosition"] == "sticky"
            assert facts["dockBottom"] <= 900 <= facts["dockBottom"] + 1
            assert facts["dockTop"] > 600
            assert facts["sideways"] <= 0
            assert facts["threadSideways"] <= 0
            await wide.screenshot(path=str(tmp_path / "wide-top.png"))
            await wide.evaluate("window.scrollTo(0, 700)")
            await wide.wait_for_timeout(300)
            scrolled = await wide.evaluate(_FACTS)
            assert scrolled["scrollY"] > 0
            # The composer and the dock's foot stay at the window's foot. Scrolled up, the dock also holds the bar with
            # the way down over the composer (item 401), so its top rises by that bar.
            assert scrolled["composerTop"] == facts["composerTop"], "the composer stays at the window's foot"
            assert scrolled["dockBottom"] == facts["dockBottom"], "the dock stays at the window's foot"
            await wide.screenshot(path=str(tmp_path / "wide-scrolled.png"))
            await wide.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
            await wide.wait_for_timeout(300)
            assert (await wide.evaluate(_FACTS))["dockTop"] == facts["dockTop"]
            await wide.screenshot(path=str(tmp_path / "wide-bottom.png"))
            assert wide_errors == []
            await wide.context.close()

            phone, phone_errors = await _page(browser, address, run.id, 390, "light")
            facts = await phone.evaluate(_FACTS)
            assert facts["threadOverflowY"] == "auto"
            assert facts["threadScrollable"] > 0
            assert facts["dockBottom"] <= 900 <= facts["dockBottom"] + 1
            assert facts["sideways"] <= 0
            assert facts["dockPosition"] == "absolute", "the composer floats over the conversation"
            assert facts["dockBackground"] == "none", "no band of the page's colour behind the composer"
            assert "blur" not in str(facts["glass"]), "the composer is a plain box since item 1330, no glass"
            assert facts["threadPaddingBottom"] >= facts["dockHeight"], "the last message clears the composer"
            await phone.screenshot(path=str(tmp_path / "phone-top.png"))
            await phone.evaluate("document.querySelector('.run-thread').scrollTop = 700")
            await phone.wait_for_timeout(300)
            scrolled = await phone.evaluate(_FACTS)
            assert scrolled["threadScrollTop"] > 0
            # The way down (item 1991) may come over the box meanwhile, the dock taller upwards; the box stays.
            assert scrolled["composerTop"] == facts["composerTop"], (
                "the box stays at the foot while the conversation scrolls"
            )
            await phone.screenshot(path=str(tmp_path / "phone-scrolled.png"))
            await phone.evaluate(
                "const thread = document.querySelector('.run-thread'); thread.scrollTop = thread.scrollHeight"
            )
            await phone.wait_for_timeout(300)
            assert (await phone.evaluate(_FACTS))["composerTop"] == facts["composerTop"]
            await phone.screenshot(path=str(tmp_path / "phone-bottom.png"))
            # A draft of several lines makes the dock taller: the conversation's end still clears it.
            await phone.locator(".dock textarea").fill(
                "\n".join(f"Line {number} of a long draft" for number in range(1, 7))
            )
            await phone.wait_for_timeout(300)
            await phone.evaluate(
                "const thread = document.querySelector('.run-thread'); thread.scrollTop = thread.scrollHeight"
            )
            await phone.wait_for_timeout(300)
            grown = await phone.evaluate(_FACTS)
            assert grown["dockHeight"] > facts["dockHeight"] + 40, (grown, facts)
            assert grown["threadPaddingBottom"] >= grown["dockHeight"], grown
            assert grown["answerBottom"] <= grown["dockTop"], grown
            await phone.screenshot(path=str(tmp_path / "phone-draft.png"))
            assert phone_errors == []
            await phone.context.close()
        finally:
            await browser.close()


_AT_THE_FOOT_NOW: str = """() => {
  const thread = document.querySelector('.run-thread');
  const box = thread !== null && thread.scrollHeight > thread.clientHeight + 4 ? thread : document.scrollingElement;
  return box.scrollHeight - box.clientHeight - box.scrollTop <= 2;
}"""

_AT_THE_FOOT: str = """() => {
  const thread = document.querySelector('.run-thread');
  const box = thread !== null && thread.scrollHeight > thread.clientHeight + 4 ? thread : document.scrollingElement;
  return { top: Math.round(box.scrollTop), max: Math.round(box.scrollHeight - box.clientHeight) };
}"""


async def test_a_chat_that_is_over_opens_at_its_foot_and_return_breaks_the_line_on_a_phone(
    runtime: Runtime, served: tuple[RunManager, str]
) -> None:
    """A finished chat opens on its newest message, wide and on a phone, not at the top of its last answer (item 440);
    and on a touch screen Return breaks the line, where the round send button sends, while a wide window keeps Enter
    for sending."""
    manager, address = served
    run: RunRecord = await manager.start(
        _GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        assert (await manager.wait(run.id)).status == "done"
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            shots: tuple[tuple[int, Literal["light", "dark"]], ...] = ((1280, "dark"), (390, "light"))
            for width, scheme in shots:
                page, errors = await _page(browser, address, run.id, width, scheme)
                await page.wait_for_timeout(900)
                where = await page.evaluate(_AT_THE_FOOT)
                assert where["max"] > 0, where
                assert where["max"] - where["top"] <= 2, (width, where)
                assert errors == []
                await page.context.close()
            # On a phone Return breaks the line and sends nothing; on a wide window Enter sends (item 440).
            for width, sends in ((390, False), (1280, True)):
                context: BrowserContext = await browser.new_context(
                    viewport={"width": width, "height": 900},
                    is_mobile=width < 500,
                    has_touch=width < 500,
                    reduced_motion="reduce",
                )
                page = await context.new_page()
                await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
                await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
                await page.goto(f"{address}/#/runs/{run.id}")
                await page.wait_for_selector(".dock textarea", timeout=15000)
                box = page.locator(".dock textarea")
                await box.fill("first line")
                await box.press("Enter")
                await page.wait_for_timeout(500)
                value: str = await box.input_value()
                if sends:
                    assert value == "", (width, value)
                else:
                    assert value == "first line\n", (width, value)
                await context.close()
        finally:
            await browser.close()


# Where the conversation stands at every frame, from the moment it is sampled: the box it scrolls in on a phone, the
# window on a wider one (run.js's `scroller`).
_SAMPLE_SCROLL: str = """() => {
  window.dotTops = [];
  const sample = () => {
    const phone = window.matchMedia('(max-width: 720px)').matches;
    const box = phone ? document.querySelector('.run-thread') : document.scrollingElement;
    window.dotTops.push(box === null ? -1 : box.scrollTop);
    window.dotSampling = requestAnimationFrame(sample);
  };
  sample();
}"""


async def _press_where_it_stands(page: Page, button: Locator) -> None:
    """Press ``button`` with the pointer where it stands, as a person does, and scroll nothing first.

    A locator's click scrolls its element into view before it presses, and when the element moved since the last frame
    it does so with ``scrollIntoView({block: "end"})``. For the Send button in the dock, which sticks to the window's
    foot, Chrome answers that by scrolling the window up about 27 px while the button stays where it was: a jump the
    page never made. On a Mac the button moves by less than a pixel in the frames after the draft is typed, so the click
    took that path in most runs there.
    """
    await expect(button).to_be_enabled()
    where = await button.bounding_box()
    assert where is not None
    await page.mouse.click(where["x"] + where["width"] / 2, where["y"] + where["height"] / 2)


async def test_a_message_sent_from_a_chat_that_is_over_goes_in_at_its_foot_without_a_jump(
    served: tuple[RunManager, str],
) -> None:
    """A message sent from a chat that is over starts its next run (item 454): the chat stays where it stood, at its
    foot, until the next run's page is drawn in its place, and is never lifted to its top and dropped back on the way,
    wide and on a phone."""
    manager, address = served
    run: RunRecord = await manager.start(
        _GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        assert (await manager.wait(run.id)).status == "done"
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            for width, scheme in ((1280, "dark"), (390, "light")):
                page, errors = await _page(browser, address, run.id, width, scheme)
                await page.wait_for_timeout(600)
                assert (await page.evaluate(_AT_THE_FOOT))["max"] > 0
                await page.evaluate(_SAMPLE_SCROLL)
                box = page.locator(".dock textarea")
                await box.fill(f"One more look at the sea, {width}.")
                await _press_where_it_stands(page, page.locator(".dock .send"))
                await page.wait_for_url(lambda url: run.id not in url, timeout=15000)
                sent = page.locator(".para", has_text=f"One more look at the sea, {width}.")
                await expect(sent).to_be_visible(timeout=15000)
                await page.wait_for_timeout(600)
                tops: list[int] = await page.evaluate("cancelAnimationFrame(window.dotSampling), window.dotTops")
                assert min(tops) >= tops[0] - 2, (width, tops[0], min(tops))
                assert errors == []
                await page.context.close()
        finally:
            await browser.close()


# Whether the run's answer was in the conversation when the run's page first stood in the window.
_DRAWN_WHOLE: str = """(() => {
  const watch = new MutationObserver(() => {
    if (document.querySelector('.run-main') !== null) {
      window.dotDrawnWhole = document.querySelector('.timeline .answer') !== null;
      watch.disconnect();
    }
  });
  watch.observe(document, { childList: true, subtree: true });
})()"""


async def test_a_chat_that_is_over_opens_drawn_whole(served: tuple[RunManager, str]) -> None:
    """A chat whose run is over opens as it ended (item 454): its events are read before the page is drawn, so its
    answer is there with the page, not filled in as its stream comes."""
    manager, address = served
    run: RunRecord = await manager.start(
        _GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        assert (await manager.wait(run.id)).status == "done"
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            page: Page = await (await browser.new_context(viewport={"width": 1280, "height": 900})).new_page()
            await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            await page.goto(ui_url(host, port, TOKEN))
            await page.add_init_script(_DRAWN_WHOLE)
            await page.goto(f"{address}/#/runs/{run.id}")
            await page.reload()
            await page.wait_for_selector(".timeline .answer", timeout=15000)
            assert await page.evaluate("window.dotDrawnWhole") is True
            await page.context.close()
        finally:
            await browser.close()


async def test_the_way_down_comes_when_the_reader_scrolls_up_in_a_chat_that_is_over_and_a_press_leads_to_its_end(
    runtime: Runtime, served: tuple[RunManager, str], tmp_path: Path
) -> None:
    """Item 1991, as the iPhone: a chat that is over opens at its foot with no arrow; scrolled up a little, past the
    start of its long answer, the arrow comes (it used to wait for the answer's start to be below the window); a press
    leads to the end and the arrow goes. The computer's arrow in the bar, 1440 by 900 in the light and the dark, and
    the phone's round one beside the capsule, 390 by 844."""
    manager, address = served
    run: RunRecord = await manager.start(
        _GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        assert (await manager.wait(run.id)).status == "done"
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            shots: tuple[tuple[int, int, Literal["light", "dark"]], ...] = (
                (1440, 900, "light"),
                (1440, 900, "dark"),
                (390, 844, "light"),
            )
            for width, height, scheme in shots:
                context: BrowserContext = await browser.new_context(
                    viewport={"width": width, "height": height}, color_scheme=scheme, reduced_motion="reduce"
                )
                page: Page = await context.new_page()
                errors: list[str] = []
                page.on("pageerror", lambda error, found=errors: found.append(str(error)))
                await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
                await page.goto(ui_url(host, port, TOKEN))
                await page.goto(f"{address}/#/runs/{run.id}")
                await page.wait_for_selector(".run-main", timeout=15000)
                await page.wait_for_timeout(1200)
                phone: bool = width < 720
                arrow: Locator = page.locator(".dock-end" if phone else ".status-bar .jump")
                await expect(arrow).to_be_hidden()
                where = await page.evaluate(_AT_THE_FOOT)
                assert where["max"] - where["top"] <= 2, (width, where)
                # The finger's scroll up, a few lines: the answer's start is still far above the window.
                await page.evaluate(
                    "document.querySelector('.run-thread').scrollTop -= 400" if phone else "window.scrollBy(0, -400)"
                )
                await expect(arrow).to_be_visible(timeout=4000)
                box = await arrow.bounding_box()
                assert box is not None
                if phone:
                    assert box["width"] == box["height"] == 44, box
                await page.screenshot(path=str(tmp_path / f"way-down-{width}-{scheme}.png"), animations="disabled")
                await arrow.click()
                # The scroll is smooth; a loaded machine takes its time.
                await page.wait_for_function(_AT_THE_FOOT_NOW, timeout=8000)
                where = await page.evaluate(_AT_THE_FOOT)
                assert where["max"] - where["top"] <= 2, ("a press leads to the end", width, where)
                await expect(arrow).to_be_hidden()
                assert errors == []
                await context.close()
        finally:
            await browser.close()


async def test_the_way_down_follows_the_reader_while_a_run_is_at_work(
    runtime: Runtime, served: tuple[RunManager, str], tmp_path: Path
) -> None:
    """Item 1991, as the iPhone: while a run works the chat follows its end and the arrow is not there; the reader's
    scroll up stops the follow and brings the arrow, their scroll back to the end starts the follow again and takes it
    away, and a press on it leads to the end. 1440 by 900 in the light and the dark, and 390 by 844."""
    manager, address = served
    first: RunRecord = await manager.start(
        _GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        assert (await manager.wait(first.id)).status == "done"
    second: RunRecord = await manager.start(
        "Pick a colour",
        "task",
        SCRIPTED_MODEL,
        first.thread_id,
        "test",
        None,
        None,
        "standard",
        None,
        # Asked in "ask": a yolo run never waits on a question (progress.can_ask_user), so it asked again until the
        # loop guard stopped it, and the test read a run that was over or not as it happened to land.
        "ask",
        False,
        (),
    )
    # The run is at work, waiting on its question: the test stands on that, not on the page being open.
    async with asyncio.timeout(_RUN_WAIT_S):
        while not await runtime.store.run_questions(second.id, ASK_USER_TOOL):  # noqa: ASYNC110 - polls the store
            await asyncio.sleep(0.1)
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            shots: tuple[tuple[int, int, Literal["light", "dark"]], ...] = (
                (1440, 900, "light"),
                (1440, 900, "dark"),
                (390, 844, "light"),
            )
            for width, height, scheme in shots:
                context: BrowserContext = await browser.new_context(
                    viewport={"width": width, "height": height}, color_scheme=scheme, reduced_motion="reduce"
                )
                page: Page = await context.new_page()
                await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
                await page.goto(ui_url(host, port, TOKEN))
                await page.goto(f"{address}/#/runs/{second.id}")
                await page.wait_for_selector(".run-main", timeout=15000)
                await page.wait_for_timeout(1500)
                phone: bool = width < 720
                arrow: Locator = page.locator(".dock-end" if phone else ".status-bar .jump")
                to_top: str = (
                    "document.querySelector('.run-thread').scrollTop = 0" if phone else "window.scrollTo(0, 0)"
                )
                to_end: str = (
                    "const t = document.querySelector('.run-thread'); t.scrollTop = t.scrollHeight"
                    if phone
                    else "window.scrollTo(0, document.documentElement.scrollHeight)"
                )
                await expect(arrow).to_be_hidden()
                await page.evaluate(to_top)
                await expect(arrow).to_be_visible(timeout=4000)
                await page.screenshot(path=str(tmp_path / f"working-{width}-{scheme}.png"), animations="disabled")
                await page.evaluate(to_end)
                await expect(arrow).to_be_hidden(timeout=4000)
                await page.evaluate(to_top)
                await expect(arrow).to_be_visible(timeout=4000)
                await arrow.click()
                # The run waits on a question, which is its answer: the first press leads to its start, and if the end
                # is still away the arrow stays and the next press leads there. The scroll is smooth; a loaded
                # machine takes its time.
                await page.wait_for_timeout(1500)
                if await arrow.is_visible():
                    await arrow.click()
                await expect(arrow).to_be_hidden(timeout=8000)
                await page.wait_for_function(_AT_THE_FOOT_NOW, timeout=8000)
                await context.close()
        finally:
            await browser.close()
            # The run waits on its question until it is stopped: it would stay in the next test's daemon.
            manager.cancel(second.id)
            async with asyncio.timeout(_RUN_WAIT_S):
                await manager.wait(second.id)


_GROW_DOCK: str = """(height) => {
  const block = document.querySelector('.dock .test-grow') ?? document.createElement('div');
  block.className = 'test-grow';
  block.style.height = `${height}px`;
  document.querySelector('.dock').prepend(block);
}"""


async def test_a_wheel_step_up_stops_the_follow_and_only_the_end_starts_it_again(
    runtime: Runtime, served: tuple[RunManager, str]
) -> None:
    """Item 2110: the reader's own move up stops the follow at once, even a wheel's step (60 px) from the end, where the
    140 px of "near the end" kept it and the next growth pulled them back down; their scroll back to the end starts it
    again. The dock growing (a block put in it, as an ask's card grows) stands for the next words: it moves the page
    only while it follows. 1440 by 900 and 390 by 844."""
    manager, address = served
    first: RunRecord = await manager.start(
        _GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        assert (await manager.wait(first.id)).status == "done"
    # In "ask", so that it waits on its question (a yolo run never does) and stays at work.
    second: RunRecord = await manager.start(
        _ASK_GOAL, "task", SCRIPTED_MODEL, first.thread_id, "test", None, None, "standard", None, "ask", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        while not await runtime.store.run_questions(second.id, ASK_USER_TOOL):  # noqa: ASYNC110 - polls the store
            await asyncio.sleep(0.1)
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            for width, height in ((1440, 900), (390, 844)):
                context: BrowserContext = await browser.new_context(
                    viewport={"width": width, "height": height}, reduced_motion="reduce"
                )
                page: Page = await context.new_page()
                await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
                await page.goto(ui_url(host, port, TOKEN))
                await page.goto(f"{address}/#/runs/{second.id}")
                await page.wait_for_selector(".run-main", timeout=15000)
                await page.wait_for_timeout(2800)
                await page.wait_for_function(_AT_THE_FOOT_NOW, timeout=4000)
                await page.mouse.move(width / 2, height / 3)
                await page.mouse.wheel(0, -60)
                await page.wait_for_timeout(400)
                await page.evaluate(_GROW_DOCK, 120)
                await page.wait_for_timeout(600)
                assert not await page.evaluate(_AT_THE_FOOT_NOW), "the page went back down after the reader moved up"
                await page.mouse.wheel(0, 4000)
                await page.wait_for_function(_AT_THE_FOOT_NOW, timeout=4000)
                await page.evaluate(_GROW_DOCK, 200)
                await page.wait_for_function(_AT_THE_FOOT_NOW, timeout=4000)
                await context.close()
        finally:
            await browser.close()
            # The run waits on its question until it is stopped: it would stay in the next test's daemon.
            manager.cancel(second.id)
            async with asyncio.timeout(_RUN_WAIT_S):
                await manager.wait(second.id)
