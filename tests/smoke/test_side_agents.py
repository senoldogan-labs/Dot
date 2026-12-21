"""The side menu shows every agent of a run (item 198): a chat at work shows every run it delegated, those
at work and those that ended, as one count (items 507 and 1327), and its name for a screen reader says how
many there are. The side menu counts the chats at work (item 202). A group chat's row at the head of the sidebar says
where the chats its team leads stand (item 2277). Scripted runs, served by a real server, wide and on a phone, light and
dark. A bot's and a group chat's rows have their menu (item 2326)."""

import asyncio
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import AgentRecord, RunRecord, TeamRecord, ThreadRecord

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "side-agents-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_SHELVES: tuple[str, ...] = ("Read the first shelf", "Read the second shelf", "Read the third shelf")
# Long enough for every look below; the run is stopped long before.
_WAIT_COMMAND: str = "sleep 300"
# A menu entry of Dot: its name and the count of its chats, which the entry shows beside it.
_DOT: re.Pattern[str] = re.compile(r"^Dot\s*\d*$")
_STEP_WAIT_S: float = 20.0
_RUN_WAIT_S: float = 30.0
_SHOTS: tuple[tuple[int, Literal["light", "dark"]], ...] = (
    (1280, "light"),
    (1280, "dark"),
    (390, "light"),
    (390, "dark"),
)


def _script() -> list[ScriptedTurn]:
    """The model's turns in the order the runs ask for them: the run delegates the three shelves in one turn; two of
    the delegated runs finish at once, whichever asks first, and the third waits in a shell command."""
    delegate: ScriptedTurn = ScriptedTurn(
        text="", calls=tuple(ScriptedCall(tool="delegate", arguments={"goal": shelf}) for shelf in _SHELVES)
    )
    done: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "The shelf is read.", "success": True}),)
    )
    wait: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool="shell", arguments={"command": _WAIT_COMMAND}),)
    )
    return [delegate, done, done, wait]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    """A runtime in a throw-away home on the scripted model."""
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _script()))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
async def served(runtime: Runtime) -> AsyncIterator[tuple[RunManager, str]]:
    """The run manager and the address of a real server over it."""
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


async def _two_done_one_working(runtime: Runtime, parent_id: str) -> list[RunRecord]:
    """The runs ``parent_id`` delegated, once two of them have ended done and the third has made its first tool call."""
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        children: list[RunRecord] = [
            run for run in await runtime.store.list_runs(100, None) if run.parent_run_id == parent_id
        ]
        working: list[RunRecord] = [run for run in children if run.status == "running"]
        if (
            len(children) == len(_SHELVES)
            and [run.status for run in children].count("done") == 2
            and len(working) == 1
            and await runtime.store.events_of_kind(working[0].id, "tool_call", 1)
        ):
            return children
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {parent_id} did not get two delegated runs done and one at work in {_STEP_WAIT_S} s")


async def _open_sidebar(browser: Browser, address: str, width: int, scheme: Literal["light", "dark"]) -> Page:
    page: Page = await browser.new_page(
        viewport={"width": width, "height": 900}, color_scheme=scheme, reduced_motion="reduce"
    )
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    await page.goto(ui_url(host, port, TOKEN))
    if width < 860:
        await page.get_by_role("button", name="Show sidebar").click()
    await _open_the_list(page)
    return page


async def _open_the_list(page: Page) -> None:
    """The bots and the group chats stand in the one list by recency (item 2780), where the list shows three rows and a
    Show more: open it, as the module's daemon keeps the chats of its other tests."""
    more: Locator = page.get_by_role("button", name=re.compile(r"show.*more", re.IGNORECASE), expanded=False)
    dot: Locator = page.locator("[data-bot='dot']")
    await page.locator("[data-bot='dot']").or_(more).first.wait_for()
    while await more.count():
        await more.first.click()
    await dot.wait_for()


async def test_the_owners_agents_are_a_menu_beside_the_search_each_to_its_page_and_all_to_every_agent(
    runtime: Runtime, served: tuple[RunManager, str], tmp_path: Path
) -> None:
    """Items 835 and 1327: the owner's agents stand in a menu behind the button beside the search (the faces of item 835
    and the rows of a phone's home, item 1259, are one quiet list): each its badge, its name and the count of its
    chats, to its page while it has no chat, the open one marked; under them All bots, New bot and Ready-made bots
    (item 2327). Wide
    and on a phone, light and dark."""
    _, address = served
    agents: dict[str, str] = {}
    async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        for name, role in (("Scout", "Looks things up"), ("Competitor Watch", "Watches the competitors' prices")):
            made: httpx.Response = await client.post(
                "/api/agents",
                json={"name": name, "role": role, "instructions": "", "effort": None, "approvals": None},
            )
            assert made.status_code == 201, made.text
            agents[name] = made.json()["id"]
        try:
            async with async_playwright() as playwright:
                browser: Browser = await playwright.chromium.launch(
                    channel=runtime.config.browser.channel, headless=True
                )
                try:
                    for width, scheme in _SHOTS:
                        page: Page = await _open_sidebar(browser, address, width, scheme)
                        button: Locator = page.get_by_role("button", name="Your bots", exact=True)
                        # The bots stand in the one list with the chats (items 2256 and 2780); the menu stays beside the
                        # search.
                        await expect(page.locator("[data-bot='dot']")).to_contain_text("Dot")
                        await button.click()
                        # A narrow window with a mouse has the menu; a touch screen's sheet is
                        # test_agent_conversation.py's.
                        menu: Locator = page.get_by_role("menu", name="Your bots")
                        items: Locator = menu.get_by_role("menuitem")
                        # Each bot has its entry with the count of its chats (none has worked yet), Dot among them
                        # (item 1245), and the entry of every bot's page is there; what else the menu holds is its own.
                        await expect(items.filter(has_text=_DOT)).to_have_count(1)
                        # Dot stands first in the menu (item 1245), before every bot the owner made.
                        await expect(items.first).to_have_text(_DOT)
                        competitor: Locator = items.filter(has_text=re.compile(r"^Competitor Watch"))
                        await expect(competitor).to_have_text(re.compile(r"\s*0$"))
                        scout: Locator = items.filter(has_text=re.compile(r"^Scout"))
                        await expect(scout).to_have_text(re.compile(r"^Scout( Two)?\s*0$"))
                        await expect(items.filter(has_text="All bots")).to_have_count(1)
                        # The way to make a bot is in the menu: its entry opens the dialog that names a new one.
                        await expect(menu.get_by_role("menuitem", name="New bot", exact=True)).to_have_count(1)
                        await expect(scout).to_have_attribute("title", "Looks things up")
                        # Each entry wears its bot's drawn face (item 2256), not two letters.
                        dot: Locator = items.filter(has_text=_DOT)
                        for entry, bot in (
                            (dot, "dot"),
                            (competitor, agents["Competitor Watch"]),
                            (scout, agents["Scout"]),
                        ):
                            faces: list[str] = await entry.locator("[data-actor]").evaluate_all(
                                "(faces) => faces.map((face) => face.dataset.actor)"
                            )
                            assert faces and set(faces) == {bot}, (bot, faces)
                        await page.screenshot(
                            path=str(tmp_path / f"agents-{width}-{scheme}.png"), animations="disabled"
                        )
                        if width < 860:
                            await page.close()
                            continue
                        # The open page's agent is marked, and the button on the page of every agent.
                        watch: Locator = items.filter(has_text="Competitor Watch")
                        await watch.click()
                        await expect(page).to_have_url(f"{address}/#/agents/{agents['Competitor Watch']}")
                        await button.click()
                        await expect(watch).to_have_attribute("aria-current", "true")
                        await expect(scout).not_to_have_attribute("aria-current", "true")
                        await items.filter(has_text="All bots").click()
                        # The page of every bot is Settings › Bots since item 1336: the sidebar is the settings' nav
                        # while it is open, with Bots its marked row, and Back to chats gives the chats' sidebar back.
                        await expect(page).to_have_url(f"{address}/#/settings/agents")
                        settings: Locator = page.get_by_role("navigation", name="Settings")
                        await expect(settings.locator("a[href='#/settings/agents']")).to_have_attribute(
                            "aria-current", "page"
                        )
                        await settings.get_by_role("link", name="Back to chats").click()
                        # A bot renamed from a page shows its new name at once, in the menu and on its chats' rows.
                        await page.evaluate(
                            "async (id) => { const { api } = await import('/js/api.js');"
                            " await api.put(`/agents/${id}`, { name: 'Scout Two', role: 'Looks things up',"
                            " instructions: '', effort: null, approvals: null }); }",
                            agents["Scout"],
                        )
                        async with page.expect_response(re.compile(r"/api/agents$")):
                            await page.evaluate("() => window.dispatchEvent(new CustomEvent('dot:agents-changed'))")
                        await button.click()
                        await expect(items.filter(has_text="Scout Two")).to_be_visible()
                        await page.keyboard.press("Escape")
                        await page.close()
                    # A bot deleted from its page leaves the menu at once; Dot stays (item 1245), All bots too.
                    page = await _open_sidebar(browser, address, 1280, "light")
                    for agent_id in agents.values():
                        await page.evaluate(
                            "async (id) => { const { api } = await import('/js/api.js');"
                            " await api.del(`/agents/${id}`); }",
                            agent_id,
                        )
                    agents.clear()
                    async with page.expect_response(re.compile(r"/api/agents$")):
                        await page.evaluate("() => window.dispatchEvent(new CustomEvent('dot:agents-changed'))")
                    await page.get_by_role("button", name="Your bots", exact=True).click()
                    entries: Locator = page.get_by_role("menu", name="Your bots").get_by_role("menuitem")
                    await expect(entries.filter(has_text=_DOT)).to_have_count(1)
                    await expect(entries.first).to_have_text(_DOT)
                    await expect(entries.filter(has_text="All bots")).to_have_count(1)
                    await expect(entries.filter(has_text="New bot")).to_have_count(1)
                    await expect(entries.filter(has_text=re.compile(r"Scout|Competitor Watch"))).to_have_count(0)
                    await page.close()
                finally:
                    await browser.close()
        finally:
            for agent_id in agents.values():
                await client.delete(f"/api/agents/{agent_id}")


async def test_the_side_menu_shows_every_agent_of_a_run_on_the_chats_row(
    runtime: Runtime, served: tuple[RunManager, str], tmp_path: Path
) -> None:
    manager, address = served
    run: RunRecord = await manager.start(
        "Read the shelves", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    delegated: list[RunRecord] = await _two_done_one_working(runtime, run.id)
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width, scheme in _SHOTS:
                page: Page = await _open_sidebar(browser, address, width, scheme)
                section: Locator = page.locator("#sidebar [data-section=working]")
                # Working holds the run's chat (item 202) as one row, and nothing hangs under it; while its run waits on
                # the one helper still at work the row's name says so in place of the count of every run it delegated
                # (item 2010).
                row: Locator = section.get_by_role("link")
                await expect(row).to_have_count(1)
                await expect(row).to_have_attribute("aria-label", re.compile(r"\b1\b.*helper", re.IGNORECASE))
                await expect(row).not_to_have_attribute("aria-label", re.compile(rf"\b{len(_SHELVES)}\b"))
                await page.screenshot(path=str(tmp_path / f"agents-{width}-{scheme}.png"))
                await page.close()
        finally:
            await browser.close()
    manager.cancel(run.id)
    async with asyncio.timeout(_RUN_WAIT_S):
        for record in (run, *delegated):
            ended: RunRecord = await manager.wait(record.id)
            assert ended.status in ("done", "cancelled"), ended


async def test_a_group_chats_row_says_where_the_chats_its_team_leads_stand(
    runtime: Runtime, served: tuple[RunManager, str], tmp_path: Path
) -> None:
    """Item 2277: a team's row said its name and what it is for whatever its chats did. A chat the team leads that works
    makes the row say Working…, and Dot's row does not; ended, the row says the chat's last words, with the unread
    dot. The run is written in the store: no model is asked."""
    _, address = served
    scribe: AgentRecord = await runtime.store.create_agent(
        "Scribe", "Writes the weekly note", "", None, None, (), None, None
    )
    # A bot in no team: Scribe, with no chat of its own, is reached inside Desk (item 3808).
    loner: AgentRecord = await runtime.store.create_agent("Loner", "", "", None, None, (), None, None)
    team: TeamRecord = await runtime.store.create_team("Desk", "Plans the launch", [scribe.id], None)
    chat: ThreadRecord = await runtime.store.create_thread("Plan the launch", "ui", team.id)
    run: RunRecord = await runtime.store.create_run(
        chat.id, "Plan the launch", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "yolo", False,
        None, None,
    )  # fmt: skip
    assert await runtime.store.set_run_status(run.id, "running")
    try:
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width, scheme in _SHOTS[::2]:
                    page: Page = await _open_sidebar(browser, address, width, scheme)
                    row: Locator = page.locator(f"[data-team='{team.id}']")
                    await expect(row).to_have_attribute("data-state", "working")
                    await expect(row).to_have_attribute("aria-label", re.compile(r"^Desk\b.*working", re.IGNORECASE))
                    # The chat is the team's: Dot's row does not say Working for it.
                    await expect(page.locator("[data-bot='dot']")).to_have_attribute("data-state", "rest")
                    # A pinned bot stands under Pinned, in the one list's head; unpinned, it stands by its recency.
                    pinned_rows: Locator = page.locator("section", has=page.get_by_role("heading", name="Pinned"))
                    idle_bot: Locator = page.locator(f"[data-bot='{loner.id}']")
                    await expect(pinned_rows.locator("[data-bot]")).to_have_count(0)
                    await idle_bot.click(button="right")
                    await page.get_by_role("menuitem", name="Pin", exact=True).click()
                    await expect(pinned_rows.locator(f"[data-bot='{loner.id}']")).to_have_count(1)
                    await idle_bot.click(button="right")
                    await page.get_by_role("menuitem", name="Unpin", exact=True).click()
                    await expect(pinned_rows.locator("[data-bot]")).to_have_count(0)
                    await expect(idle_bot).to_have_count(1)
                    await expect(page.locator(f"[data-bot='{scribe.id}']")).to_have_count(0)
                    await page.screenshot(path=str(tmp_path / f"team-working-{width}-{scheme}.png"))
                    await page.close()
                assert await runtime.store.finish_run(run.id, "done", "The launch plan is in plan.md.")
                page = await _open_sidebar(browser, address, 1280, "light")
                row = page.locator(f"[data-team='{team.id}']")
                await expect(row).to_have_attribute("data-state", "rest")
                await expect(row).to_have_attribute("aria-label", re.compile(r"^Desk\b.*unread", re.IGNORECASE))
                await page.screenshot(path=str(tmp_path / "team-rest-1280-light.png"))
                await page.close()
            finally:
                await browser.close()
    finally:
        await runtime.store.finish_run(run.id, "cancelled", "")
        await runtime.store.delete_threads([chat.id])
        await runtime.store.delete_team(team.id)
        await runtime.store.delete_agent(scribe.id)
        await runtime.store.delete_agent(loner.id)


async def test_a_bots_and_a_group_chats_row_have_their_menu(
    runtime: Runtime, served: tuple[RunManager, str], tmp_path: Path
) -> None:
    """Item 2326: holding a group chat's row showed nothing, and a bot's row had no menu either. A right-click, the
    context-menu key and the row's "…" open it: a group chat's Mark read while one of its chats is unread, Group
    settings to its page, Start fresh (item 2650: the group has a main chat to leave) and Remove… with its page's
    confirmation; a bot's Delete… with its page's; Dot with nothing unread has none. Wide and on a phone, light and
    dark."""
    _, address = served
    scribe: AgentRecord = await runtime.store.create_agent(
        "Scribe", "Writes the weekly note", "", None, None, (), None, None
    )
    team: TeamRecord = await runtime.store.create_team("Desk", "Plans the launch", [scribe.id], None)
    chat: ThreadRecord = await runtime.store.create_thread("Plan the launch", "ui", team.id)
    run: RunRecord = await runtime.store.create_run(
        chat.id, "Plan the launch", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "yolo", False,
        None, None, None,
    )  # fmt: skip
    assert await runtime.store.finish_run(run.id, "done", "The launch plan is in plan.md.")
    # The module's daemon keeps the chats of the tests before this one: Dot's are read, so that it has nothing unread.
    for each in await runtime.store.list_threads(1000):
        if each.id != chat.id:
            await runtime.store.see_thread(each.id, True)
    try:
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width, scheme in _SHOTS[1:3]:
                    page: Page = await _open_sidebar(browser, address, width, scheme)
                    row: Locator = page.locator(f"[data-team='{team.id}']")
                    await row.click(button="right")
                    menu: Locator = page.get_by_role("menu", name="Desk")
                    # The menu holds what the owner does with a group chat: read it, pin it, hide it, see its settings,
                    # start it fresh, remove it. Their order is the menu's own.
                    for command in ("Mark read", "Pin", "Hide", "Group settings", "Start fresh", "Remove…"):
                        await expect(menu.get_by_role("menuitem", name=command, exact=True)).to_have_count(1)
                    await page.screenshot(path=str(tmp_path / f"team-menu-{width}-{scheme}.png"))
                    await expect(menu.get_by_role("menuitem").first).to_be_focused()
                    await page.keyboard.press("Escape")
                    await expect(menu).to_have_count(0)
                    await expect(row).to_be_focused()
                    await page.close()
                page = await _open_sidebar(browser, address, 1280, "light")
                row = page.locator(f"[data-team='{team.id}']")
                await expect(row).to_have_attribute("aria-label", re.compile("unread", re.IGNORECASE))
                await row.click(button="right")
                menu = page.get_by_role("menu", name="Desk")
                await menu.get_by_role("menuitem", name="Mark read").click()
                await expect(row).not_to_have_attribute("aria-label", re.compile("unread", re.IGNORECASE))
                # The context-menu key opens it from the focused row, with nothing unread now: no Mark read, the rest
                # stays.
                await row.focus()
                await page.keyboard.press("ContextMenu")
                await expect(menu.get_by_role("menuitem", name="Mark read")).to_have_count(0)
                for command in ("Pin", "Hide", "Group settings", "Start fresh", "Remove…"):
                    await expect(menu.get_by_role("menuitem", name=command, exact=True)).to_have_count(1)
                await menu.get_by_role("menuitem", name="Group settings").click()
                await expect(page).to_have_url(f"{address}/#/teams/{team.id}/edit")
                # Dot with nothing unread has no menu.
                await page.locator("[data-bot='dot']").click(button="right")
                await expect(page.get_by_role("menu")).to_have_count(0)
                await page.mouse.click(5, 5)
                # The row's "…", where the pointer rests, removes the team as its page does, and its page gives way.
                await row.hover()
                await page.get_by_role("button", name="Actions for Desk").click()
                await menu.get_by_role("menuitem", name="Remove…").click()
                dialog: Locator = page.get_by_role("dialog")
                await expect(dialog).to_contain_text("Remove Desk?")
                await dialog.get_by_role("button", name="Remove").click()
                await expect(page).to_have_url(f"{address}/#/settings/agents")
                await page.get_by_role("navigation", name="Settings").get_by_role("link", name="Back to chats").click()
                await expect(page.locator(f"[data-team='{team.id}']")).to_have_count(0)
                assert [each.id for each in await runtime.store.list_teams()] == []
                bot: Locator = page.locator(f"[data-bot='{scribe.id}']")
                await bot.click(button="right")
                await page.get_by_role("menu", name="Scribe").get_by_role("menuitem", name="Delete…").click()
                await expect(dialog).to_contain_text("Delete Scribe?")
                await dialog.get_by_role("button", name="Delete").click()
                await expect(bot).to_have_count(0)
                assert scribe.id not in [each.id for each in await runtime.store.list_agents()]
                await page.close()
            finally:
                await browser.close()
    finally:
        await runtime.store.delete_threads([chat.id])
        if team.id in [each.id for each in await runtime.store.list_teams()]:
            await runtime.store.delete_team(team.id)
        if scribe.id in [each.id for each in await runtime.store.list_agents()]:
            await runtime.store.delete_agent(scribe.id)
