"""A chat's menu (item 130): the "…" button of a chat's row, a right-click on the row and the context-menu key open the
same menu, which the arrow keys walk and Escape closes; from it a chat is pinned above the list and stays so after a
reload, named in its row (Enter keeps the name, Escape leaves it), its link copied, chosen for deletion with others, and
deleted after a question; on a phone the button always shows, beside the unread dot, and it and a finger's hold of the
row open the menu as a sheet from the foot of the screen (item 1079)."""

import asyncio
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Locator, Page, async_playwright, expect
from test_themes import _base

from dotagent.agent.manager import RunManager
from dotagent.agent.rewind import CHAT_REWOUND_EVENT
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord, ThreadRecord, ThreadSummary

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "chat-menu-test-token"
# The seeded chats are unread (item 131): their runs are over, and nobody opened them.
_ITEMS: list[str] = ["Pin", "Mark read", "Rename", "Copy link", "Select", "Hide", "Delete"]
# How long the page may take to store a name it already shows (it checks the daemon's proof first, item 143).
_STORED_WITHIN_S: float = 5.0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    """A runtime in a home of its own, so that the chats are only the ones made here."""
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
async def client(runtime: Runtime) -> AsyncIterator[httpx.AsyncClient]:
    """A client of a real uvicorn server on a free port, so the browser can open the UI."""
    manager: RunManager = RunManager(runtime)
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
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()


@pytest_asyncio.fixture(loop_scope="module")
async def browser(runtime: Runtime) -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        launched: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            yield launched
        finally:
            await launched.close()


async def _seed(runtime: Runtime, title: str) -> RunRecord:
    """A chat a person started, whose one run is over, so that nothing keeps it from being deleted."""
    thread: ThreadRecord = await runtime.store.create_thread(title, "test")
    run: RunRecord = await runtime.store.create_run(
        thread.id,
        f"{title} goal",
        "chat",
        SCRIPTED_MODEL,
        None,
        "test",
        "medium",
        "standard",
        None,
        "ask",
        False,
        None,
        None,
    )
    await runtime.store.finish_run(run.id, "done", "Done.")
    return run


async def _chats(client: httpx.AsyncClient) -> list[ThreadSummary]:
    answer: httpx.Response = await client.get("/api/threads")
    assert answer.status_code == 200, answer.text
    return [ThreadSummary.model_validate(item) for item in answer.json()]


async def _stored_titles(client: httpx.AsyncClient, expected: list[str]) -> None:
    """Wait until the daemon has the chats under ``expected``: the page shows a new name at once and stores it after."""
    deadline: float = time.monotonic() + _STORED_WITHIN_S
    while (titles := [chat.title for chat in await _chats(client)]) != expected:
        assert time.monotonic() < deadline, titles
        await asyncio.sleep(0.05)


async def _list_rested(page: Page) -> None:
    """Wait until the side menu's rows stop being redrawn. A redraw closes the menu opened over them (menu.js), so a
    menu opened while the list is still painting — after a delete, or on a machine under load — is taken away under the
    mouse."""
    await page.evaluate(
        """() => new Promise((done) => {
          const runs = document.querySelector(".side-runs") ?? document.body;
          let quiet = 0;
          const observer = new MutationObserver(() => { quiet = 0; });
          observer.observe(runs, {childList: true, subtree: true, characterData: true});
          const step = () => {
            quiet += 1;
            if (quiet >= 8) {
              observer.disconnect();
              done();
            } else {
              requestAnimationFrame(step);
            }
          };
          requestAnimationFrame(step);
        })"""
    )


async def _rested(menu: Locator) -> None:
    """Wait until the menu stops moving. It opens with a short animation, and under load the frames come so far apart
    that a click or a key lands on it mid-way: its own box moves between two frames and the browser's check of where to
    press gives up."""
    await menu.evaluate(
        """node => new Promise((done) => {
          let before = null;
          let still = 0;
          const step = () => {
            const box = node.getBoundingClientRect();
            const now = [box.x, box.y, box.width, box.height].join(":");
            still = now === before ? still + 1 : 0;
            before = now;
            if (still >= 3) {
              done();
            } else {
              requestAnimationFrame(step);
            }
          };
          requestAnimationFrame(step);
        })"""
    )


async def _signed_in(context: BrowserContext, client: httpx.AsyncClient) -> tuple[Page, list[str]]:
    """A page of `context` signed in on the home, with the errors it throws."""
    host, port = _base(client)
    page: Page = await context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
    # Dot's row stands in the list among the chats (item 2780), one of the three rows it shows: the list is left opened.
    await page.add_init_script("localStorage.setItem('dot.sideOpened', JSON.stringify({ chats: true }))")
    await page.goto(ui_url(host, port, TOKEN))
    return page, errors


def _row(page: Page, title: str) -> Locator:
    return page.locator(".side-chat", has=page.get_by_text(title, exact=True))


async def test_a_chats_menu_pins_names_copies_chooses_and_deletes_it(
    browser: Browser, client: httpx.AsyncClient, runtime: Runtime, tmp_path: Path
) -> None:
    host, port = _base(client)
    trip: RunRecord = await _seed(runtime, "Trip notes")
    await _seed(runtime, "Garden plan")
    reading: RunRecord = await _seed(runtime, "Reading list")
    context: BrowserContext = await browser.new_context(
        viewport={"width": 1280, "height": 800},
        color_scheme="light",
        reduced_motion="reduce",
        permissions=["clipboard-read", "clipboard-write"],
    )
    try:
        page, errors = await _signed_in(context, client)
        assert await page.evaluate("() => matchMedia('(hover: hover)').matches")
        titles = page.locator(".side-runs .side-run-goal")
        labels = page.locator(".side-runs h3.side-label")
        await expect(titles).to_have_text(["Reading list", "Garden plan", "Trip notes"])

        # The "…" button hides at rest and shows over the unread dot where the pointer rests; it opens the menu under
        # itself and closes it again. The arrow keys, Home and End walk the items, round; Escape gives the focus back.
        garden: Locator = _row(page, "Garden plan")
        more: Locator = garden.get_by_role("button", name="More for Garden plan")
        await expect(more).to_have_css("opacity", "0")
        await garden.hover()
        await expect(more).to_have_css("opacity", "1")
        await expect(garden.locator(".side-unread")).to_be_hidden()
        await _list_rested(page)
        await more.click()
        menu: Locator = page.get_by_role("menu", name="Garden plan")
        await expect(menu.get_by_role("menuitem")).to_have_text(_ITEMS)
        await _rested(menu)
        await expect(more).to_have_attribute("aria-expanded", "true")
        await expect(menu.get_by_role("menuitem", name="Pin")).to_be_focused()
        for key, item in (("ArrowDown", "Mark read"), ("End", "Delete"), ("ArrowDown", "Pin"), ("ArrowUp", "Delete")):
            await page.keyboard.press(key)
            await expect(menu.get_by_role("menuitem", name=item)).to_be_focused()
        await page.screenshot(path=str(tmp_path / "menu-1280-light.png"), animations="disabled")
        # A click between the items keeps the keys with the menu.
        await menu.locator(".menu-separator").click()
        await page.keyboard.press("ArrowDown")
        await expect(menu.get_by_role("menuitem", name="Pin")).to_be_focused()
        await page.keyboard.press("Escape")
        await expect(menu).to_have_count(0)
        await expect(more).to_be_focused()
        await expect(more).to_have_attribute("aria-expanded", "false")
        await more.click()
        await expect(menu).to_be_visible()
        await more.click()
        await expect(menu).to_have_count(0)

        # Pin: the chat goes above the list, under Pinned, and the daemon keeps it there after a reload.
        await more.click()
        await menu.get_by_role("menuitem", name="Pin").click()
        await expect(labels).to_have_text(["Pinned"])
        await expect(titles).to_have_text(["Garden plan", "Reading list", "Trip notes"])
        await expect(garden.locator("a.side-run")).to_be_focused()
        assert [chat.title for chat in await _chats(client) if chat.pinned_at is not None] == ["Garden plan"]
        await page.reload()
        await expect(labels).to_have_text(["Pinned"])
        await expect(titles).to_have_text(["Garden plan", "Reading list", "Trip notes"])

        # A right-click opens the same menu at the pointer, the one open before closing; Rename makes the name a field
        # in the row, and Enter keeps what was typed.
        await more.click()
        reading_link: Locator = _row(page, "Reading list").locator("a.side-run")
        box = await reading_link.bounding_box()
        assert box is not None
        await reading_link.click(button="right", position={"x": 40, "y": 8})
        menu = page.get_by_role("menu", name="Reading list")
        await expect(page.get_by_role("menu")).to_have_count(1)
        placed = await menu.bounding_box()
        assert placed is not None
        assert abs(placed["x"] - box["x"] - 40) < 1 and abs(placed["y"] - box["y"] - 8) < 1, (placed, box)
        await page.screenshot(path=str(tmp_path / "pinned-1280-light.png"), animations="disabled")
        # The list read and painted again under it (another chat renamed and rewound, as a run starting elsewhere paints
        # it) keeps the menu of a row the paint kept: it closed under the owner's hand before.
        for old, new in (("Trip notes", "Trip plans"), ("Trip plans", "Trip notes")):
            assert await runtime.store.retitle_thread(trip.thread_id, old, new)
            await runtime.bus.emit(trip.id, CHAT_REWOUND_EVENT, {"thread_id": trip.thread_id}, True)
            await expect(page.locator(".side-runs .side-run-goal", has_text=new)).to_have_count(1)
            await expect(menu).to_be_visible()
        await menu.get_by_role("menuitem", name="Rename").click()
        field: Locator = page.get_by_role("textbox", name="Chat name")
        await expect(field).to_be_focused()
        await expect(field).to_have_value("Reading list")
        await page.screenshot(path=str(tmp_path / "rename-1280-light.png"), animations="disabled")
        await field.fill("  Books to read ")
        await field.press("Enter")
        await expect(field).to_have_count(0)
        books: Locator = _row(page, "Books to read")
        await expect(books.locator("a.side-run")).to_be_focused()
        assert [chat.title for chat in await _chats(client)] == ["Garden plan", "Books to read", "Trip notes"]

        # Escape leaves the old name, whatever was typed; a right-click in the field is the field's own.
        await books.locator("a.side-run").click(button="right")
        await page.get_by_role("menu", name="Books to read").get_by_role("menuitem", name="Rename").click()
        await field.click(button="right")
        await expect(page.get_by_role("menu")).to_have_count(0)
        await expect(field).to_be_focused()
        await field.fill("Something else")
        await field.press("Escape")
        await expect(field).to_have_count(0)
        await expect(titles).to_have_text(["Garden plan", "Books to read", "Trip notes"])
        assert [chat.title for chat in await _chats(client)] == ["Garden plan", "Books to read", "Trip notes"]

        # The context-menu key opens the menu of the row with the focus; Copy link puts the chat's address on the
        # clipboard and gives the focus back to the row.
        trip_link: Locator = _row(page, "Trip notes").locator("a.side-run")
        await trip_link.focus()
        await page.keyboard.press("Shift+F10")
        menu = page.get_by_role("menu", name="Trip notes")
        await expect(menu.get_by_role("menuitem", name="Pin")).to_be_focused()
        for _ in ("Mark read", "Rename", "Copy link"):
            await page.keyboard.press("ArrowDown")
        await expect(menu.get_by_role("menuitem", name="Copy link")).to_be_focused()
        await page.keyboard.press("Enter")
        await expect(page.locator(".toast", has_text="Link copied.")).to_be_visible()
        await expect(trip_link).to_be_focused()
        copied: str = await page.evaluate("() => navigator.clipboard.readText()")
        assert copied == f"http://{host}:{port}/#/runs/{trip.id}"

        # Select starts choosing chats with this one ticked and its box focused; Escape stops.
        await trip_link.click(button="right")
        await page.get_by_role("menu", name="Trip notes").get_by_role("menuitem", name="Select").click()
        tick: Locator = page.get_by_role("checkbox", name="Trip notes")
        await expect(tick).to_be_checked()
        await expect(tick).to_be_focused()
        await expect(page.get_by_role("checkbox", name="Garden plan")).not_to_be_checked()
        await expect(page.locator(".side-count")).to_have_text("1 chat selected")
        await page.keyboard.press("Escape")
        await expect(page.locator("input.side-check")).to_have_count(0)
        await expect(titles).to_have_text(["Garden plan", "Books to read", "Trip notes"])
        # Each chat keeps its agent's badge once the choosing ends.
        await expect(page.locator("a.side-run:has(.side-badge-face)")).to_have_count(3)

        # Delete asks first, with the focus on Cancel, which keeps the chat; Delete takes it and, as it was the chat
        # open, the page goes home.
        await books.locator("a.side-run").click()
        await expect(page).to_have_url(re.compile(f"#/runs/{reading.id}$"))
        await expect(books.locator("a.side-run")).to_have_attribute("aria-current", "page")
        # Only the chat open is marked: its bot's row (here Dot's) stands for the bot, not for the chat (item 2879).
        await expect(page.locator(".side-bot")).to_have_count(1)
        await expect(page.locator(".side-bot[aria-current]")).to_have_count(0)
        await expect(page.locator("a.side-run[aria-current]")).to_have_count(1)
        books_more: Locator = books.get_by_role("button", name="More for Books to read")
        await books_more.click()
        await page.get_by_role("menu", name="Books to read").get_by_role("menuitem", name="Delete").click()
        dialog: Locator = page.get_by_role("dialog")
        await expect(dialog.get_by_role("heading")).to_have_text("Delete this chat?")
        await expect(dialog.get_by_role("button", name="Cancel")).to_be_focused()
        await page.screenshot(path=str(tmp_path / "delete-1280-light.png"), animations="disabled")
        await dialog.get_by_role("button", name="Cancel").click()
        await expect(dialog).to_have_count(0)
        await expect(titles).to_have_text(["Garden plan", "Books to read", "Trip notes"])
        await books_more.click()
        await page.get_by_role("menu", name="Books to read").get_by_role("menuitem", name="Delete").click()
        await dialog.get_by_role("button", name="Delete").click()
        await expect(page.locator(".toast", has_text="Deleted 1 chat.")).to_be_visible()
        await expect(titles).to_have_text(["Garden plan", "Trip notes"])
        await expect(page).not_to_have_url(re.compile("#/runs/"))
        assert [chat.title for chat in await _chats(client)] == ["Garden plan", "Trip notes"]

        # A right-click on the "…" button opens the menu too; Unpin puts the chat back in the list; the menu reads in
        # the dark scheme as in the light one.
        await page.emulate_media(color_scheme="dark")
        await garden.get_by_role("button", name="More for Garden plan").click(button="right")
        menu = page.get_by_role("menu", name="Garden plan")
        await expect(menu.get_by_role("menuitem").first).to_have_text("Unpin")
        await page.screenshot(path=str(tmp_path / "menu-1280-dark.png"), animations="disabled")
        await menu.get_by_role("menuitem", name="Unpin").click()
        await expect(labels).to_have_count(0)
        assert all(chat.pinned_at is None for chat in await _chats(client))

        # Leaving the name's field for another place keeps the name and leaves the focus where it went.
        await garden.locator("a.side-run").click(button="right")
        await page.get_by_role("menu", name="Garden plan").get_by_role("menuitem", name="Rename").click()
        await field.fill("Garden notes")
        search: Locator = page.get_by_role("searchbox", name="Search chats")
        await search.click()
        await expect(titles).to_have_text(["Garden notes", "Trip notes"])
        await expect(search).to_be_focused()
        await _stored_titles(client, ["Garden notes", "Trip notes"])
        await expect(page.locator(".toast.error")).to_have_count(0)
        assert errors == []
    finally:
        await context.close()


async def test_on_a_phone_the_button_of_a_chats_menu_always_shows_beside_the_age_and_opens_a_sheet(
    browser: Browser, client: httpx.AsyncClient, runtime: Runtime, tmp_path: Path
) -> None:
    await _seed(runtime, "Phone chat")
    context: BrowserContext = await browser.new_context(
        viewport={"width": 390, "height": 844},
        is_mobile=True,
        has_touch=True,
        color_scheme="light",
        reduced_motion="reduce",
    )
    try:
        page, errors = await _signed_in(context, client)
        # Reapply Chromium's touch input to the committed page: CI sometimes reports the Mac's pointer after navigation.
        device = await context.new_cdp_session(page)
        await device.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
        await page.wait_for_function("() => matchMedia('(hover: none) and (pointer: coarse)').matches")
        assert await page.evaluate("() => matchMedia('(hover: none)').matches")
        await page.get_by_role("button", name="Show sidebar").tap()
        row: Locator = _row(page, "Phone chat")
        more: Locator = row.get_by_role("button", name="More for Phone chat")
        await expect(more).to_have_css("opacity", "1")
        dot: Locator = row.locator(".side-unread")
        await expect(dot).to_be_visible()
        dot_box, more_box = await dot.bounding_box(), await more.bounding_box()
        assert dot_box is not None and more_box is not None
        assert dot_box["x"] + dot_box["width"] <= more_box["x"], (dot_box, more_box)

        # On a phone the menu is a sheet from the foot of the screen (item 1079), as an iPhone's action sheets are: its
        # choices, then Cancel; the drawer stays open when one is chosen.
        await more.tap()
        sheet: Locator = page.get_by_role("dialog", name="Phone chat")
        await expect(sheet.get_by_role("menu", name="Phone chat").get_by_role("menuitem")).to_have_text(_ITEMS)
        placed = await sheet.bounding_box()
        assert placed is not None
        assert placed["y"] + placed["height"] >= 844 - 1 and placed["width"] <= 390, placed
        await page.screenshot(path=str(tmp_path / "menu-390-light.png"), animations="disabled")
        # The sheet holds the focus, not its first choice, which a phone drew ringed as if chosen (item 1086).
        await expect(sheet).to_be_focused()
        await sheet.get_by_role("button", name="Cancel").tap()
        await expect(sheet).to_have_count(0)
        # The "…" a finger pressed keeps no tint of a pointer resting on it: a phone has none (item 1086).
        assert await page.evaluate("() => !matchMedia('(hover: hover)').matches")
        assert await more.evaluate("(button) => getComputedStyle(button).backgroundColor") == "rgba(0, 0, 0, 0)"
        # Escape closes the sheet, and the drawer under it stays (item 1086: the drawer took the key, and the sheet
        # stayed half closed).
        await more.tap()
        await expect(sheet).to_be_visible()
        await page.keyboard.press("Escape")
        await expect(sheet).to_have_count(0)
        await expect(page.locator(".shell")).to_have_attribute("data-sidebar", "open")
        # A finger's hold of the row opens the same sheet, and its click opens no chat.
        link: Locator = row.locator("a.side-run")
        box = await link.bounding_box()
        assert box is not None
        point = {"pointerType": "touch", "isPrimary": True, "clientX": box["x"] + 30, "clientY": box["y"] + 10}
        await link.dispatch_event("pointerdown", point)
        await page.wait_for_timeout(600)
        await link.dispatch_event("pointerup", point)
        await link.dispatch_event("click", point)
        await expect(sheet).to_be_visible()
        await expect(page).not_to_have_url(re.compile("#/runs/"))
        await sheet.get_by_role("menuitem", name="Pin").tap()
        await expect(page.locator(".side-runs h3.side-label").first).to_have_text("Pinned")
        await expect(row.get_by_role("button", name="More for Phone chat")).to_be_in_viewport()
        assert await page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
        await page.screenshot(path=str(tmp_path / "pinned-390-light.png"), animations="disabled")
        await expect(page.locator(".toast.error")).to_have_count(0)
        assert errors == []
    finally:
        await context.close()


async def test_on_a_phone_a_swipe_from_the_left_edge_goes_back_as_an_iphone_app_does(
    browser: Browser, client: httpx.AsyncClient, runtime: Runtime
) -> None:
    """Item 1079: a Home Screen app has no Back of the browser; a finger from the screen's left edge goes back (from a
    chat opened from the list, to the list), and one from inside the screen does not."""
    run: RunRecord = await _seed(runtime, "Swipe chat")
    context: BrowserContext = await browser.new_context(
        viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, reduced_motion="reduce"
    )
    try:
        page, errors = await _signed_in(context, client)
        await page.get_by_role("button", name="Show sidebar").tap()
        await _row(page, "Swipe chat").locator("a.side-run").tap()
        await expect(page).to_have_url(re.compile(f"#/runs/{run.id}"))
        shell: Locator = page.locator(".shell")
        await expect(shell).to_have_attribute("data-sidebar", "closed")
        swipe: str = """([from, to]) => {
            const stage = document.querySelector(".stage");
            const touch = (x) => new Touch({ identifier: 1, target: stage, clientX: x, clientY: 400 });
            const begin = { touches: [touch(from)], changedTouches: [touch(from)], bubbles: true };
            stage.dispatchEvent(new TouchEvent("touchstart", begin));
            const end = { touches: [], changedTouches: [touch(to)], bubbles: true };
            stage.dispatchEvent(new TouchEvent("touchend", end));
        }"""
        await page.evaluate(swipe, [120, 300])
        await page.wait_for_timeout(300)
        await expect(shell).to_have_attribute("data-sidebar", "closed")
        # A chat opened from the list goes back to the list.
        await page.evaluate(swipe, [6, 200])
        await expect(shell).to_have_attribute("data-sidebar", "open")
        assert errors == []
    finally:
        await context.close()


async def test_on_a_phone_a_tap_of_the_plus_opens_the_files_and_a_hold_opens_its_menu(
    browser: Browser, client: httpx.AsyncClient
) -> None:
    """Item 1089: a finger's tap of the composer's "+" opens the files at once, as a messaging app's does (the phone's
    own menu of the photos, the camera and the files), and a finger's hold opens Dot's menu of the "+"."""
    context: BrowserContext = await browser.new_context(
        viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, reduced_motion="reduce"
    )
    try:
        page, errors = await _signed_in(context, client)
        plus: Locator = page.locator(".composer .plus-button").last
        sheet: Locator = page.locator("dialog.menu-sheet")
        async with page.expect_file_chooser() as chosen:
            await plus.tap()
        assert (await chosen.value).is_multiple()
        await expect(sheet).to_have_count(0)
        # A hold's click opens no file picker over the sheet: the picker's clicks are counted, as one dispatched
        # without a finger's tap would open none.
        await page.evaluate(
            "() => { window.pickerClicks = 0; const click = HTMLInputElement.prototype.click;"
            " HTMLInputElement.prototype.click = function () {"
            " if (this.type === 'file') { window.pickerClicks += 1; } return click.call(this); }; }"
        )
        point = {"pointerType": "touch", "isPrimary": True}
        await plus.dispatch_event("pointerdown", point)
        await page.wait_for_timeout(600)
        await plus.dispatch_event("pointerup", point)
        await plus.dispatch_event("click", point)
        await expect(sheet).to_be_visible()
        await expect(sheet.get_by_role("menuitem", name="Add files")).to_be_visible()
        assert await page.evaluate("() => window.pickerClicks") == 0
        await expect(page.locator(".toast.error")).to_have_count(0)
        assert errors == []
    finally:
        await context.close()
