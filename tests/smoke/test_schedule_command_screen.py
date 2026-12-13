"""A command schedule on Scheduled tasks (item 2323), on a real server and a real headless Chrome, wide and 390 px wide:
its row wears the Command badge, its Details show the command, its folder and the last result in red when it failed, and
its editor holds the command, its folder and its time limit where a goal and the model's choices stand, and saves them.
No model is called."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.scheduler.command import command_goal
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import COMMAND_MODEL, RunRecord, ScheduleCommand, ScheduleRecord, ThreadRecord

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "command-schedule-token"
COMMAND: ScheduleCommand = ScheduleCommand(command="./run-daily.sh --all", cwd="/tmp", timeout_s=300)
RESULT: str = "[exit 3 in 0.4s]\nError: the page did not load."


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]\ngoal_mode = false\n\n[assistant]\ndeveloper_mode = true\n",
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


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def address(runtime: Runtime) -> AsyncIterator[str]:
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
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()


async def _failed_firing(runtime: Runtime, record: ScheduleRecord) -> RunRecord:
    """A firing of ``record`` that ended failed with :data:`RESULT`, as a command run ends."""
    store = runtime.store
    thread: ThreadRecord = await store.create_thread("Daily games", SCHEDULE_SOURCE)
    await store.link_schedule_thread(thread.id, record.id)
    run: RunRecord = await store.create_run(
        thread.id, record.goal, "task", COMMAND_MODEL, None, SCHEDULE_SOURCE, "medium", "standard", None, "ask", False,
        None, None,
    )  # fmt: skip
    await store.finish_run(run.id, "failed", RESULT)
    await store.record_schedule_outcome(record.id, "failed", None)
    return run


async def _fits(page: Page) -> None:
    width: int = await page.evaluate("document.documentElement.clientWidth")
    assert await page.evaluate("document.documentElement.scrollWidth") <= width


async def test_a_command_schedule_shows_its_command_and_last_result_and_saves_its_edit(
    runtime: Runtime, address: str, tmp_path: Path
) -> None:
    record: ScheduleRecord = await create_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        ScheduleRequest(
            name="Daily games",
            goal=command_goal(COMMAND),
            cron="0 9 * * *",
            at=None,
            mode="task",
            options=UNSET_OPTIONS.model_copy(update={"command": COMMAND}),
        ),
        time.time(),
        None,
    )
    await _failed_firing(runtime, record)
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width in (1280, 390):
                page: Page = await browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
                await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
                await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
                await page.goto(f"{address}/#/settings/schedules")
                row: Locator = page.locator(f'[data-schedule="{record.id}"]')
                await expect(row.get_by_text("Command", exact=True)).to_be_visible()
                await expect(row.locator("[data-experimental]")).to_have_text("Experimental")
                await row.get_by_label("Details of Daily games").click()
                command: Locator = row.get_by_role("group", name="Command · in /tmp")
                await expect(command).to_contain_text(COMMAND.command)
                last: Locator = row.get_by_role("group", name="Last result")
                await expect(last).to_contain_text("Error: the page did not load.")
                await expect(last).to_have_class("code-block bad code-out")
                await last.scroll_into_view_if_needed()
                await _fits(page)
                await page.screenshot(path=str(tmp_path / f"command-row-{width}.png"), animations="disabled")
                # The editor: the command, its folder and its time limit; no goal, no model.
                await page.goto(f"{address}/#/settings/schedules/{record.id}")
                await expect(page.get_by_label("Command", exact=True)).to_have_value(COMMAND.command)
                await expect(
                    page.locator(".set-row-title", has_text="Command").locator("[data-experimental]")
                ).to_have_text("Experimental")
                await expect(page.get_by_label("Folder", exact=True)).to_have_value("/tmp")
                await expect(page.get_by_label("Time limit in seconds", exact=True)).to_have_value("300")
                await expect(page.get_by_label("Goal", exact=True)).to_have_count(0)
                await expect(page.get_by_label("Model", exact=True)).to_have_count(0)
                await _fits(page)
                await page.screenshot(path=str(tmp_path / f"command-editor-{width}.png"), animations="disabled")
                await page.goto(f"{address}/#/settings/schedules/new")
                await expect(
                    page.locator(".set-row-title", has_text="Check first").locator("[data-experimental]")
                ).to_be_visible()
                await page.close()
            # A change of its time limit is saved, and its goal says the new one.
            page = await browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
            await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
            await page.goto(f"{address}/#/settings/schedules/{record.id}")
            await page.get_by_label("Time limit in seconds", exact=True).fill("90")
            await page.get_by_role("button", name="Save changes").click()
            await expect(page.locator(f'[data-schedule="{record.id}"]')).to_be_visible()
            await page.close()
        finally:
            await browser.close()
    saved: ScheduleRecord = await runtime.store.get_schedule(record.id)
    assert saved.options.command == COMMAND.model_copy(update={"timeout_s": 90})
    assert saved.goal == command_goal(COMMAND.model_copy(update={"timeout_s": 90}))
    async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        listed: httpx.Response = await client.get(f"/api/schedules/{record.id}")
    assert listed.json()["last_result"] == RESULT
