"""Unscheduled (item 2850) in a real browser, wide and on a phone, against a real server: the top of Settings ›
Scheduled tasks lists Dot's list, each thing with who wrote it, and nothing in it can be switched or given a trigger;
a thing that is done is not listed, and neither is an objective (item 3429); and nothing runs past the screen's
edge."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.proactive.todos import OWNER_SOURCE, add_todo
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import ObjectiveWorkflow, TodoRecord

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "unscheduled-token"
_SHOTS: tuple[tuple[int, Literal["light", "dark"]], ...] = ((1280, "light"), (390, "dark"))
_OVER_PX: int = 1
_OVERFLOW: str = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


class Served:
    def __init__(self, address: str, runtime: Runtime) -> None:
        self.address: str = address
        self.runtime: Runtime = runtime

    @property
    def port(self) -> int:
        return int(self.address.rpartition(":")[2])


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def served(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Served]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[memory]\nembed_enabled = false\n", encoding="utf-8"
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    now: float = time.time()
    # Dot's list: one the owner wrote, one Dot did, one that is done (not listed); two objectives (not listed).
    for title, source in (("Book the dentist", OWNER_SOURCE), ("Tidy the downloads", "initiative")):
        made: TodoRecord | str = await add_todo(runtime.store, title, "It helps.", source, None, False)
        assert isinstance(made, TodoRecord)
    finished: TodoRecord | str = await add_todo(runtime.store, "Old thing", "", "initiative", None, False)
    assert isinstance(finished, TodoRecord)
    await runtime.store.set_todo(finished.id, "open", "done", 1, None, "Done.")
    await runtime.store.add_objective("Learn Finnish", "Weekly lessons.", "", ObjectiveWorkflow(), False)
    await runtime.store.add_objective("Watch the lease", "Read on a page.", "", ObjectiveWorkflow(), True)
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
        started_at=now,
        stopping=stopping,
    )
    server: DotServer = DotServer(serving_config(create_app(context)), stopping)
    serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started:
        assert not serving.done(), "the server stopped while starting"
        await asyncio.sleep(0.05)
    try:
        yield Served(f"http://127.0.0.1:{port}", runtime)
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()
        await close_runtime(runtime)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(served: Served) -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        launched: Browser = await playwright.chromium.launch(
            channel=served.runtime.config.browser.channel, headless=True
        )
        try:
            yield launched
        finally:
            await launched.close()


async def _opened(browser: Browser, served: Served, width: int, scheme: Literal["light", "dark"]) -> Page:
    context: BrowserContext = await browser.new_context(
        viewport={"width": width, "height": 900}, color_scheme=scheme, reduced_motion="reduce"
    )
    page: Page = await context.new_page()
    await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
    await page.goto(ui_url("127.0.0.1", served.port, TOKEN))
    await page.goto(f"{served.address}/#/settings/schedules")
    return page


async def test_the_section_lists_what_has_no_trigger_with_who_wrote_it_and_changes_nothing(
    browser: Browser, served: Served
) -> None:
    for width, scheme in _SHOTS:
        page: Page = await _opened(browser, served, width, scheme)
        section: Locator = page.locator("[data-unscheduled]")
        await expect(section.get_by_role("heading", name="Unscheduled")).to_be_visible()
        rows: Locator = section.locator(".set-row")
        await expect(rows).to_have_count(2)
        await expect(rows.filter(has_text="Book the dentist")).to_contain_text("You wrote it")
        await expect(rows.filter(has_text="Book the dentist")).to_contain_text("Dot's list")
        await expect(rows.filter(has_text="Tidy the downloads")).to_contain_text("Dot wrote it")
        await expect(section.get_by_text("Learn Finnish")).to_have_count(0)
        await expect(section.get_by_text("Watch the lease")).to_have_count(0)
        await expect(section.get_by_text("Old thing")).to_have_count(0)
        # Read-only: nothing on a row switches, edits or links.
        await expect(section.get_by_role("switch")).to_have_count(0)
        await expect(section.get_by_role("link")).to_have_count(0)
        over: object = await page.evaluate(_OVERFLOW)
        assert isinstance(over, int | float) and over <= _OVER_PX, f"{width}: {over} px past the screen's edge"
        await page.context.close()
    async with httpx.AsyncClient(base_url=served.address, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        answer: httpx.Response = await client.get("/api/standing-orders/unscheduled")
    assert answer.status_code == 200
    assert [(row["kind"], row["written_by"]) for row in answer.json()] == [("todo", "owner"), ("todo", "dot")]
