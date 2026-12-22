"""The chats a channel's messages made (item 619) stand in a section of their own at the foot of the sidebar:
"iMessage", with a count and no mark (item 828), outside the list. It folds and keeps its fold over a reload, and the
chats have no fold or heading of their own since item 855 (nor days' since item 2763); a chat at work
stands under Working, as every chat does (item 202), and comes back to its section; a search finds its chats folded or
not; a pinned one stays under Pinned; choosing chats to delete and the arrow keys reach it. Scripted runs, served by a
real server, wide and on a phone."""

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import pytest
import pytest_asyncio
from channel_stand_ins import PROVIDER, Replies, finish
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord, ThreadRecord

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "side-channels-token"
_RUN_WAIT_S: float = 30.0
_WIDTHS: tuple[int, ...] = (1280, 390)
_FOLDS: str = "dot.sideFolds"
_OVERFLOW: str = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def replies() -> Replies:
    return Replies()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory, replies: Replies) -> AsyncIterator[Runtime]:
    """A runtime in a throw-away home on the scripted model, so that the chats are only the ones made here."""
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(PROVIDER, replies)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def address(runtime: Runtime, manager: RunManager) -> AsyncIterator[str]:
    """The address of a real server over the manager."""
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
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        stopping.set()
        await serving


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(runtime: Runtime) -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        launched: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            yield launched
        finally:
            await launched.close()


async def _done(manager: RunManager, replies: Replies, goal: str, source: str, thread: str | None) -> RunRecord:
    """A run that ends at its first step, in the chat ``thread`` (a new one for ``None``)."""
    replies.push(finish("Done."))
    run: RunRecord = await manager.start(
        goal, "task", SCRIPTED_MODEL, thread, source, None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        assert (await manager.wait(run.id)).status == "done"
    return run


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def garden(manager: RunManager, replies: Replies) -> RunRecord:
    """A chat typed in the page."""
    return await _done(manager, replies, "Plan the garden", "test", None)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def imessage(runtime: Runtime, manager: RunManager, replies: Replies, garden: RunRecord) -> ThreadRecord:
    """The chat the router makes for iMessage (a thread whose source is the channel's id) with a run an owner's message
    started and that ended, made after the garden's."""
    thread: ThreadRecord = await runtime.store.create_thread("iMessage", "imessage")
    await _done(manager, replies, "what is two and two?", "imessage", thread.id)
    return thread


async def _words(page: Page, key: str, **values: str | int) -> str:
    """What the page itself says for ``key``: the test looks for a control, a section or a note by the words the page
    gives it, so a change of wording moves both."""
    words: str = await page.evaluate(
        "([key, values]) => import('/js/i18n.js').then((i18n) => i18n.t(key, values))", [key, values]
    )
    assert words, key
    return words


def _heading(name: str, count: int) -> re.Pattern[str]:
    """The label of a section of the sidebar: its name and how many chats it holds."""
    return re.compile(rf"^\s*{re.escape(name)}\W*{count}\s*$")


async def _open(browser: Browser, address: str, width: int, scheme: Literal["light", "dark"] = "light") -> Page:
    """A page on the sidebar: on a phone the sidebar is shown first."""
    context = await browser.new_context(
        viewport={"width": width, "height": 900}, color_scheme=scheme, reduced_motion="reduce"
    )
    page: Page = await context.new_page()
    await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
    if width < 860:
        await page.get_by_role("button", name=await _words(page, "shell.showSidebar")).click()
    return page


async def _reopen(page: Page, width: int) -> None:
    await page.reload()
    if width < 860:
        await page.get_by_role("button", name=await _words(page, "shell.showSidebar")).click()


async def _fits(page: Page, what: str) -> None:
    over: object = await page.evaluate(_OVERFLOW)
    assert isinstance(over, int | float) and over <= 1, f"{what}: {over} px past the screen's edge"


def _section(page: Page) -> Locator:
    return page.locator("#sidebar .side-channels section[data-channel=imessage]")


def _fold(page: Page) -> Locator:
    return _section(page).locator("> .side-label .side-fold")


async def test_a_sidebar_with_no_chat_of_a_channel_has_no_section_for_it(
    browser: Browser, address: str, garden: RunRecord
) -> None:
    for width in _WIDTHS:
        page: Page = await _open(browser, address, width)
        await expect(page.locator("#sidebar .side-runs a.side-run", has_text="Plan the garden")).to_have_count(1)
        await expect(page.locator("#sidebar .side-channels section")).to_have_count(0)
        await expect(page.locator("#sidebar .side-channels")).to_have_js_property("clientHeight", 0)
        await page.context.close()


async def test_the_chats_of_a_channel_stand_at_the_foot_with_a_count_and_not_among_the_days(
    browser: Browser, address: str, garden: RunRecord, imessage: ThreadRecord, tmp_path: Path
) -> None:
    for width in _WIDTHS:
        page: Page = await _open(browser, address, width)
        sidebar: Locator = page.locator("#sidebar")
        days: Locator = sidebar.locator(".side-runs")
        # The list holds the other chat alone, under no heading; the channel's chat is not among them.
        await expect(days.locator(".side-group > .side-label")).to_have_count(0)
        await expect(days.locator(".side-chat > a.side-run .side-run-goal")).to_have_text(["Plan the garden"])
        # Its section: the name and how many, with no mark (item 828), then its chat as any chat's row is, opening its
        # latest run.
        await expect(_section(page)).to_have_count(1)
        await expect(_section(page).locator("> .side-label")).to_have_text(_heading("iMessage", 1))
        await expect(_section(page).locator("> .side-label svg")).to_have_count(1)  # the chevron alone
        await expect(_fold(page)).to_have_attribute("aria-expanded", "true")
        row: Locator = _section(page).locator(".side-chat")
        await expect(row).to_have_count(1)
        await expect(row.locator("a.side-run .side-run-goal")).to_have_text("iMessage")
        await expect(row.locator("a.side-run .side-chat-words")).to_have_count(0)
        await expect(row.get_by_role("button", name="More for iMessage")).to_have_count(1)
        # At the foot: below the last of the list.
        below: object = await page.evaluate(
            "() => document.querySelector('.side-channels').getBoundingClientRect().top"
            " >= document.querySelector('.side-runs').getBoundingClientRect().bottom - 1"
        )
        assert below is True
        # Opened, the row is the open chat and the page is its latest run.
        await row.locator("a.side-run").click()
        await expect(row.locator("a.side-run")).to_have_attribute("aria-current", "page")
        await expect(page).to_have_url(re.compile(r"#/runs/run_\w+$"))
        await _fits(page, f"{width} with the section")
        await page.screenshot(path=str(tmp_path / f"side-channel-{width}.png"))
        await page.context.close()


async def test_the_section_folds_and_keeps_its_fold_over_a_reload(
    runtime: Runtime, browser: Browser, address: str, garden: RunRecord, imessage: ThreadRecord, tmp_path: Path
) -> None:
    for width in _WIDTHS:
        # A chat nobody has read since its run ended (opening it, as the test before did, reads it).
        await runtime.store.see_thread(imessage.id, False)
        page: Page = await _open(browser, address, width)
        sidebar: Locator = page.locator("#sidebar")
        row: Locator = _section(page).locator(".side-chat")
        await expect(row).to_have_count(1)
        await _fold(page).click()
        await expect(_fold(page)).to_have_attribute("aria-expanded", "false")
        await expect(row).to_have_count(0)
        await expect(_section(page).locator("> .side-label")).to_have_text(_heading("iMessage", 1))
        # The chat nobody has read: its dot stands on the label while it is folded, and it is told to a screen reader.
        dot: Locator = _section(page).locator("> .side-label .side-label-dot")
        await expect(dot).to_be_visible()
        await expect(dot).to_have_attribute("aria-label", await _words(page, "side.unread"))
        await expect(_section(page).locator("> .side-label")).to_have_text(_heading("iMessage", 1))
        await page.screenshot(path=str(tmp_path / f"side-channel-folded-{width}.png"))
        folds: object = json.loads(await page.evaluate(f"() => localStorage.getItem('{_FOLDS}')"))
        assert isinstance(folds, dict) and folds.get("imessage") is True
        # The focus stays on the label that was pressed.
        await expect(_fold(page)).to_be_focused()
        # Reloaded, it is still folded; the days are not.
        await _reopen(page, width)
        await expect(_fold(page)).to_have_attribute("aria-expanded", "false")
        await expect(sidebar.locator(".side-runs .side-chat")).to_have_count(1)
        await expect(row).to_have_count(0)
        # The days have no fold of their own (item 855): no "Chats" label to fold them.
        await expect(sidebar.locator(".side-runs h3.side-label .side-fold")).to_have_count(0)
        await _fold(page).click()
        await expect(_fold(page)).to_have_attribute("aria-expanded", "true")
        await expect(row).to_have_count(1)
        await expect(dot).to_be_hidden()
        folds = json.loads(await page.evaluate(f"() => localStorage.getItem('{_FOLDS}')"))
        assert isinstance(folds, dict) and folds.get("imessage") is False
        await page.context.close()


async def test_a_chat_at_work_stands_under_working_as_every_chat_does_and_comes_back_to_its_section(
    browser: Browser,
    address: str,
    manager: RunManager,
    replies: Replies,
    garden: RunRecord,
    imessage: ThreadRecord,
    tmp_path: Path,
) -> None:
    for width in _WIDTHS:
        replies.gate = asyncio.Event()
        replies.push(finish("Slow answer."))
        run: RunRecord = await manager.start(
            "and tomorrow?",
            "task",
            SCRIPTED_MODEL,
            imessage.id,
            "imessage",
            None,
            None,
            "standard",
            None,
            "yolo",
            False,
            (),
        )
        try:
            page: Page = await _open(browser, address, width)
            working: Locator = page.locator("#sidebar [data-section=working]")
            await expect(working.locator(".side-chat")).to_have_count(1)
            chat: Locator = working.locator(".side-chat").filter(
                has=page.locator(f"a.side-run[href='#/runs/{run.id}']")
            )
            await expect(chat).to_have_count(1)
            await expect(chat.locator(".side-badge-face .avatar[data-living]")).to_have_count(1)
            await expect(chat.locator(".side-live, .side-chat-working")).to_have_count(0)
            await expect(chat.locator("a.side-run .side-run-goal")).to_have_text("iMessage")
            # It stands once: its section holds no chat while its run works, and so is not there.
            await expect(_section(page)).to_have_count(0)
            await page.screenshot(path=str(tmp_path / f"side-channel-working-{width}.png"))
            replies.gate.set()
            async with asyncio.timeout(_RUN_WAIT_S):
                assert (await manager.wait(run.id)).status == "done"
            replies.gate = None
            # Once it rests it is back in its section, and Working is gone.
            await expect(working).to_have_count(0)
            await expect(_section(page).locator("> .side-label")).to_have_text(_heading("iMessage", 1))
            await expect(_section(page).locator(".side-badge-face .avatar[data-living]")).to_have_count(0)
            await page.context.close()
        finally:
            if replies.gate is not None:
                replies.gate.set()
                replies.gate = None
            await manager.wait(run.id)


async def test_a_search_finds_the_chats_of_a_channel_folded_or_not(
    browser: Browser, address: str, garden: RunRecord, imessage: ThreadRecord
) -> None:
    for width in _WIDTHS:
        page: Page = await _open(browser, address, width)
        search: Locator = page.get_by_role("searchbox", name=await _words(page, "side.search"))
        await _fold(page).click()
        await expect(_section(page).locator(".side-chat")).to_have_count(0)
        # Folded, the section shows what a search finds in it; the list shows what it finds there.
        await search.fill("imess")
        await expect(_section(page).locator(".side-chat")).to_have_count(1)
        await expect(page.locator("#sidebar .side-runs .side-chat")).to_have_count(0)
        await search.fill("garden")
        await expect(_section(page)).to_have_count(0)
        await expect(page.locator("#sidebar .side-runs .side-chat")).to_have_count(1)
        # A word no chat says: since item 2032 the search finds a message holding any of its words too ("like" or
        # "it" of an answer), and the list says nothing while it shows finds. The finds say "Searching…" while the
        # Mac looks, and go once it found nothing: in the end the one note left is the list's.
        await search.fill("xyzzy")
        await expect(page.locator("#sidebar .side-note")).to_have_text(
            [await _words(page, "sidebar.noMatch", query="xyzzy")]
        )
        await expect(_section(page)).to_have_count(0)
        # Enter opens the first chat the search found, in a section as in the list.
        await search.fill("imess")
        await search.press("Enter")
        await expect(page).to_have_url(re.compile(r"#/runs/run_\w+$"))
        if width < 860:
            # On a phone the drawer closes once a chat is opened.
            await page.get_by_role("button", name=await _words(page, "shell.showSidebar")).click()
        # With the search gone the section is folded as the owner left it.
        await search.fill("")
        await expect(_fold(page)).to_have_attribute("aria-expanded", "false")
        await expect(_section(page).locator(".side-chat")).to_have_count(0)
        await _fold(page).click()
        await page.context.close()


async def test_a_pinned_chat_of_a_channel_stays_under_pinned_where_the_owner_put_it(
    runtime: Runtime, browser: Browser, address: str, garden: RunRecord, imessage: ThreadRecord
) -> None:
    await runtime.store.pin_thread(imessage.id, True)
    try:
        for width in _WIDTHS:
            page: Page = await _open(browser, address, width)
            days: Locator = page.locator("#sidebar .side-runs")
            await expect(days.locator(".side-group > .side-label")).to_have_text([await _words(page, "side.pinned")])
            await expect(days.locator(".side-group").first.locator(".side-run-goal")).to_have_text(["iMessage"])
            await expect(_section(page)).to_have_count(0)
            await page.context.close()
    finally:
        await runtime.store.pin_thread(imessage.id, False)
    page = await _open(browser, address, 1280)
    await expect(_section(page).locator("> .side-label")).to_have_text(_heading("iMessage", 1))
    await page.context.close()


async def test_choosing_chats_to_delete_includes_the_chat_of_a_channel_and_the_arrow_keys_reach_it(
    browser: Browser, address: str, garden: RunRecord, imessage: ThreadRecord
) -> None:
    for width in _WIDTHS:
        page: Page = await _open(browser, address, width)
        # The arrow keys walk from the last of the days into the section.
        last: Locator = page.locator("#sidebar .side-runs a.side-run").last
        await last.focus()
        await page.keyboard.press("ArrowDown")
        await expect(_section(page).locator("a.side-run")).to_be_focused()
        await page.keyboard.press("ArrowUp")
        await expect(last).to_be_focused()
        # Choosing: a box for each chat, the section's included, and Select all counts both.
        await _fold(page).click()
        await last.click(button="right")
        await (
            page.get_by_role("menu")
            .get_by_role("menuitem", name=await _words(page, "sidebar.select"), exact=True)
            .click()
        )
        await expect(page.locator("#sidebar input.side-check")).to_have_count(2)
        await expect(_section(page).locator("input.side-check")).to_have_count(1)
        await page.get_by_role("button", name=await _words(page, "sidebar.selectAll")).click()
        await expect(page.locator("#sidebar .side-count")).to_have_text(
            await _words(page, "sidebar.selectedMany", count=2)
        )
        await page.keyboard.press("Escape")
        await expect(page.locator("#sidebar input.side-check")).to_have_count(0)
        # The fold the owner left is back, as the days are.
        await expect(_fold(page)).to_have_attribute("aria-expanded", "false")
        await _fold(page).click()
        await page.context.close()


async def test_dots_own_chats_are_in_no_list_unless_they_work_or_are_pinned_and_a_search_finds_them(
    runtime: Runtime, browser: Browser, address: str, manager: RunManager, replies: Replies, garden: RunRecord
) -> None:
    """Item 2763: the chats of Dot's own initiative and of the schedules are in no list (the Dot's work section of items
    822 and 855 is gone); one at work stands under Working like any chat, one the owner pinned stays under Pinned, and a
    search for words finds it."""
    own: ThreadRecord = await runtime.store.create_thread("Tidy the notes", "initiative")
    await _done(manager, replies, "On my own initiative: Tidy the notes", "initiative", own.id)
    goals: str = "#sidebar .side-runs .side-chat a.side-run .side-run-goal"
    for width in _WIDTHS:
        page: Page = await _open(browser, address, width)
        await expect(page.locator(goals)).to_have_text(["Plan the garden"])
        await expect(page.locator("#sidebar .side-channels section[data-channel=work]")).to_have_count(0)
        # A search for its words finds it, as it finds any chat.
        await page.get_by_role("searchbox", name="Search chats").fill("tidy")
        await expect(page.locator(goals)).to_have_text(["Tidy the notes"])
        await page.context.close()
    await runtime.store.pin_thread(own.id, True)
    try:
        page = await _open(browser, address, 1280)
        await expect(page.locator("#sidebar .side-runs > .side-group > .side-label")).to_have_text(
            [await _words(page, "side.pinned")]
        )
        await expect(page.locator(goals)).to_have_text(["Tidy the notes", "Plan the garden"])
        await page.context.close()
    finally:
        await runtime.store.pin_thread(own.id, False)
    replies.gate = asyncio.Event()
    replies.push(finish("Slow answer."))
    run: RunRecord = await manager.start(
        "Tidy the notes again",
        "task",
        SCRIPTED_MODEL,
        own.id,
        "initiative",
        None,
        None,
        "standard",
        None,
        "yolo",
        False,
        (),
    )
    try:
        page = await _open(browser, address, 1280)
        working: Locator = page.locator("#sidebar [data-section=working]")
        await expect(working.locator(".side-chat a.side-run .side-run-goal")).to_have_text(["Tidy the notes"])
        replies.gate.set()
        async with asyncio.timeout(_RUN_WAIT_S):
            assert (await manager.wait(run.id)).status == "done"
        replies.gate = None
        # Once it rests it is in no list again.
        await expect(working).to_have_count(0)
        await expect(page.locator(goals)).to_have_text(["Plan the garden"])
        await page.context.close()
    finally:
        if replies.gate is not None:
            replies.gate.set()
            replies.gate = None
        await manager.wait(run.id)


@pytest.mark.parametrize("source", ["review", "delegate", "team", "initiative", "schedule"])
async def test_a_code_review_and_a_helpers_chat_are_in_no_section_of_the_sidebar(
    runtime: Runtime,
    browser: Browser,
    address: str,
    manager: RunManager,
    replies: Replies,
    garden: RunRecord,
    source: str,
) -> None:
    """Item 2464: the pre-push hook's reviews and the helpers' chats are machinery the lead follows, not the owner's
    conversations; no section of the sidebar holds them, and the Code reviews section is gone. The work sent to a bot
    (item 2718) is in no list either, and the Bots' work section that held it (item 1082) is gone; nor is a chat of
    Dot's own initiative or schedules (item 2763), whose Dot's work section is gone."""
    desk: ThreadRecord = await runtime.store.create_thread("Review of the branch", source)
    await _done(manager, replies, "Review the pushed commits", source, desk.id)
    for width in _WIDTHS:
        page: Page = await _open(browser, address, width)
        sidebar: Locator = page.locator("#sidebar")
        await expect(sidebar.locator(".side-chat").first).to_be_visible()
        await expect(sidebar.get_by_text("Review the pushed commits")).to_have_count(0)
        await expect(sidebar.get_by_text("Review of the branch")).to_have_count(0)
        await expect(sidebar.locator(".side-channels section[data-channel=reviews]")).to_have_count(0)
        await expect(sidebar.locator(".side-channels section[data-channel=agents]")).to_have_count(0)
        await expect(sidebar.locator(".side-channels section[data-channel=work]")).to_have_count(0)
        await page.context.close()


_SWIPE_LEFT: str = """(row) => {
    const box = row.getBoundingClientRect();
    const at = (x) => new Touch({ identifier: 1, target: row, clientX: x, clientY: box.top + box.height / 2 });
    const send = (kind, x, touching) => row.dispatchEvent(
        new TouchEvent(kind, { touches: touching ? [at(x)] : [], changedTouches: [at(x)], bubbles: true }),
    );
    send("touchstart", box.right - 20, true);
    send("touchmove", box.right - 80, true);
    send("touchmove", box.right - 140, true);
    send("touchend", box.right - 140, false);
}"""


async def test_a_swipe_hides_a_chat_under_hidden_and_a_swipe_there_brings_it_back(
    runtime: Runtime, browser: Browser, address: str, manager: RunManager, replies: Replies, garden: RunRecord
) -> None:
    """Item 2465: on a phone a swipe to the left on a chat's row hides it, where it deleted nothing and offered nothing
    before; the chat stands under Hidden at the foot of the list, folded, the drawer stays open, and a swipe on its
    row there brings it back. Nothing is deleted."""
    run: RunRecord = await _done(manager, replies, "Sort the photos", "test", None)
    context = await browser.new_context(
        viewport={"width": 390, "height": 900}, reduced_motion="reduce", has_touch=True, is_mobile=True
    )
    page: Page = await context.new_page()
    await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
    await page.get_by_role("button", name=await _words(page, "shell.showSidebar")).click()
    sidebar: Locator = page.locator("#sidebar")
    row: Locator = sidebar.locator(f".side-runs .side-chat[data-chat={run.thread_id}]")
    await expect(row).to_have_count(1)
    await row.evaluate(_SWIPE_LEFT)
    await expect(row).to_have_count(0)
    await expect(page.locator(".toast", has_text=await _words(page, "sidebar.chatHidden"))).to_be_visible()
    hidden: Locator = sidebar.locator(".side-channels section[data-channel=hidden]")
    await expect(hidden.locator("> .side-label")).to_have_text(_heading(await _words(page, "side.hidden"), 1))
    await expect(sidebar).to_be_visible()
    assert (await runtime.store.get_thread(run.thread_id)).id == run.thread_id
    await hidden.locator("> .side-label .side-fold").click()
    shelved: Locator = hidden.locator(f".side-chat[data-chat={run.thread_id}]")
    await expect(shelved).to_have_count(1)
    await shelved.evaluate(_SWIPE_LEFT)
    await expect(hidden).to_have_count(0)
    await expect(row).to_have_count(1)
    await _fits(page, "390 after a swipe")
    await context.close()


async def test_the_chats_have_no_heading_and_no_select_button_over_the_first(
    browser: Browser, address: str, garden: RunRecord, imessage: ThreadRecord
) -> None:
    """Items 855, 2763 and 2885: the owner found the sidebar busy. The chats have no "Chats" heading of their own, no
    day's, and no Select button over the first chat: choosing chats to delete starts from a chat row's menu, which ticks
    that row and gives every other row its box, until Escape leaves it."""
    page: Page = await _open(browser, address, 1280)
    sidebar: Locator = page.locator("#sidebar")
    await expect(sidebar.get_by_role("heading", name="Chats")).to_have_count(0)
    await expect(sidebar.locator(".side-runs h3.side-label")).to_have_count(0)
    await expect(sidebar.get_by_role("button", name=await _words(page, "sidebar.select"), exact=True)).to_have_count(0)
    await expect(sidebar.locator("input.side-check")).to_have_count(0)
    first: Locator = sidebar.locator(".side-runs .side-chat a.side-run").first
    await first.click(button="right")
    await (
        page.get_by_role("menu").get_by_role("menuitem", name=await _words(page, "sidebar.select"), exact=True).click()
    )
    boxes: Locator = sidebar.locator("input.side-check")
    assert await boxes.count() >= 2
    await expect(sidebar.locator("input.side-check:checked")).to_have_count(1)
    await expect(sidebar.locator(".side-count")).to_have_text(await _words(page, "sidebar.selectedOne", count=1))
    await page.keyboard.press("Escape")
    await expect(boxes).to_have_count(0)
    await page.context.close()


_BELOW: str = """() => {
    const at = '#sidebar .side-channels section[data-channel=hidden]';
    const hidden = document.querySelector(at).getBoundingClientRect();
    const own = '#sidebar .side-runs :is(.side-chat, .side-bot)';
    const channels = '#sidebar .side-channels section:not([data-channel=hidden]) .side-chat';
    const rows = [...document.querySelectorAll(own + ', ' + channels)];
    const bottoms = rows.map((row) => row.getBoundingClientRect().bottom);
    return { rows: rows.length, lowest: Math.max(...bottoms), top: hidden.top };
}"""


async def test_bots_and_group_chats_stand_in_the_one_list_with_their_faces_and_hidden_is_at_the_very_foot(
    runtime: Runtime, browser: Browser, address: str, garden: RunRecord, imessage: ThreadRecord, tmp_path: Path
) -> None:
    """Item 2780: the sidebar had a Bots and group chats section over the chats, and a Hidden fold of bots up there,
    apart from the chats'. A bot's row and a group chat's row stand in the same one list as the chats, by the time of
    their newest chat (a group made after a bot above it, both above the older chat), each wearing its face; a bot the
    owner hides goes under the one Hidden at the very foot, under every chat (iMessage's section too), with the chats
    the owner hid."""
    scribe = await runtime.store.create_agent("Scribe", "Writes the weekly note", "", None, None, (), None, None)
    # The group's bot is another: one that only a group has stands in no list of chats (item 3808).
    clerk = await runtime.store.create_agent("Clerk", "Keeps the launch list", "", None, None, (), None, None)
    team = await runtime.store.create_team("Desk", "Plans the launch", [clerk.id], None)
    try:
        for width in _WIDTHS:
            page: Page = await _open(browser, address, width)
            sidebar: Locator = page.locator("#sidebar")
            await expect(sidebar.locator(".side-bots")).to_have_count(0)
            await expect(sidebar.get_by_role("heading", name="Bots and group chats")).to_have_count(0)
            # The list is cut at three rows (item 2281): open it to see every row it holds.
            more: Locator = sidebar.locator(".side-runs .side-show-more[aria-expanded='false']")
            await expect(sidebar.locator(f".side-runs .side-bot[data-team='{team.id}']")).to_be_visible()
            while await more.count():
                await more.first.click()
            listed: Locator = sidebar.locator(".side-runs").locator(".side-chat, .side-bot")
            bot: Locator = sidebar.locator(f".side-runs .side-bot[data-bot='{scribe.id}']")
            group: Locator = sidebar.locator(f".side-runs .side-bot[data-team='{team.id}']")
            await expect(bot).to_have_count(1)
            await expect(group).to_have_count(1)
            await expect(sidebar.locator(".side-runs .side-bot[data-bot='dot']")).to_have_count(1)
            # Their faces are drawn, a group's bots' together, so that they are known among the chats.
            await expect(bot.locator(".side-bot-face .avatar")).to_have_count(1)
            await expect(group.locator(".side-team-faces .avatar")).to_have_count(1)
            # By recency: the group made last, the bot made before it, then the older chat of the garden.
            order: list[str] = await listed.evaluate_all(
                "(rows) => rows.map((row) => row.dataset.team ?? row.dataset.bot ?? row.dataset.chat)"
            )
            assert order.index(team.id) < order.index(scribe.id) < order.index(garden.thread_id), order
            await page.screenshot(path=str(tmp_path / f"one-list-{width}.png"))
            # Hide the bot: it leaves the list for the Hidden fold, the one Hidden of the sidebar, below every chat.
            await bot.click(button="right")
            await page.get_by_role("menuitem", name=await _words(page, "sidebar.hideRow"), exact=True).click()
            await expect(bot).to_have_count(0)
            hidden: Locator = sidebar.locator(".side-channels section[data-channel=hidden]")
            await expect(
                sidebar.get_by_role("button", name=re.compile(rf"^{re.escape(await _words(page, 'side.hidden'))}"))
            ).to_have_count(1)
            await expect(hidden.locator("> .side-label")).to_have_text(_heading(await _words(page, "side.hidden"), 1))
            below: dict[str, float] = await page.evaluate(_BELOW)
            assert below["rows"] > 2 and below["top"] >= below["lowest"] - 1, below
            await hidden.locator("> .side-label .side-fold").click()
            await expect(hidden.locator(f".side-bot[data-bot='{scribe.id}']")).to_have_count(1)
            await expect(hidden.locator(f".side-bot[data-bot='{scribe.id}'] .side-bot-face .avatar")).to_have_count(1)
            below = await page.evaluate(_BELOW)
            assert below["top"] >= below["lowest"] - 1, below
            await _fits(page, f"{width} with the bot under Hidden")
            await hidden.locator(f".side-bot[data-bot='{scribe.id}']").click(button="right")
            await page.get_by_role("menuitem", name=await _words(page, "sidebar.unhideRow"), exact=True).click()
            await expect(hidden).to_have_count(0)
            await expect(sidebar.locator(f".side-runs .side-bot[data-bot='{scribe.id}']")).to_have_count(1)
            # Item 2880: a group chat hides the same way, stays hidden after a reload and comes back with Unhide.
            await group.click(button="right")
            await page.get_by_role("menuitem", name=await _words(page, "sidebar.hideRow"), exact=True).click()
            await expect(group).to_have_count(0)
            await expect(hidden.locator("> .side-label")).to_have_text(_heading(await _words(page, "side.hidden"), 1))
            assert (await runtime.store.get_team(team.id)).hidden_at is not None
            await _reopen(page, width)
            await expect(sidebar.locator(".side-runs .side-bot[data-bot='dot']")).to_have_count(1)
            await expect(group).to_have_count(0)
            await expect(hidden.locator("> .side-label")).to_have_text(_heading(await _words(page, "side.hidden"), 1))
            if await hidden.locator(f".side-bot[data-team='{team.id}']").count() == 0:
                await hidden.locator("> .side-label .side-fold").click()
            await expect(hidden.locator(f".side-bot[data-team='{team.id}'] .side-team-faces .avatar")).to_have_count(1)
            await _fits(page, f"{width} with the group chat under Hidden")
            await hidden.locator(f".side-bot[data-team='{team.id}']").click(button="right")
            await page.get_by_role("menuitem", name=await _words(page, "sidebar.unhideRow"), exact=True).click()
            await expect(hidden).to_have_count(0)
            while await more.count():
                await more.first.click()
            await expect(group).to_have_count(1)
            assert (await runtime.store.get_team(team.id)).hidden_at is None
            await page.context.close()
    finally:
        await runtime.store.delete_team(team.id)
        await runtime.store.delete_agent(scribe.id)
