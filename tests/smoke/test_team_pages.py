"""The pages of teams (item 610) in a real Chrome, over a real daemon whose model is the scripted one: the Agents page
shows bots and group chats in one grid, a team a card with its agents' faces (four, the rest counted)
and its newest chat, and the agents a grid of compact cards, two to four across a wide window and one on a phone; a
team's page takes a message that starts a run of Dot's in a chat with the team, which the sidebar and the chat's bar
name, and the chat's next message goes on in it; a team with no agent left takes none; a removed team leaves its agents
and its chats, and its page says it is gone; and the owner puts agents together as a team and changes it."""

import asyncio
import re
import secrets
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_RUN_WAIT_S: float = 60.0
TOKEN: str = f"MARKER-{secrets.token_hex(8)}"
ANSWER: ScriptedTurn = ScriptedTurn(text="Handled.", calls=())
# What the browser measures of the agents' grid: the cards of its first row, the tallest card, and the columns.
_GRID: str = """(selector) => {
  const boxes = [...document.querySelectorAll(selector)].map((node) => node.getBoundingClientRect());
  const first = boxes[0];
  return {
    count: boxes.length,
    across: boxes.filter((box) => Math.abs(box.top - first.top) < 2).length,
    columns: new Set(boxes.map((box) => Math.round(box.left))).size,
    tallest: Math.max(...boxes.map((box) => box.height)),
    widest: Math.max(...boxes.map((box) => box.right)),
    sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  };
}"""
# Whether a line of text stands on one line and is not cut by its own box but by an ellipsis.
_ONE_LINE: str = """(node) => {
  const style = getComputedStyle(node);
  return node.getBoundingClientRect().height < parseFloat(style.lineHeight) * 1.5;
}"""


class _Recorder:
    """The scripted model, keeping every request it is sent."""

    def __init__(self) -> None:
        self.script: ScriptedProvider = ScriptedProvider(_PROVIDER, [])
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        return await self.script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self.script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self.script.list_models()

    async def aclose(self) -> None:
        return None


MODEL: _Recorder = _Recorder()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"'
        "\n\n[memory]\nembed_enabled = false\n\n[agent]"
        "\ngoal_mode = false"
        "\n\n[assistant]\ndeveloper_mode = true",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, MODEL)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture(loop_scope="module")
async def client(runtime: Runtime, manager: RunManager) -> AsyncIterator[httpx.AsyncClient]:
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
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_RUN_WAIT_S
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving


async def _agent(client: httpx.AsyncClient, name: str, role: str) -> JsonObject:
    made = await client.post(
        "/api/agents",
        json={
            "name": name,
            "role": role,
            "instructions": "",
            "effort": None,
            "approvals": None,
            "tools": ["shell"],
        },
    )
    assert made.status_code == 201, made.text
    return made.json()


async def _team(client: httpx.AsyncClient, name: str, purpose: str, agents: list[JsonObject]) -> JsonObject:
    made = await client.post(
        "/api/teams", json={"name": name, "purpose": purpose, "agents": [agent["id"] for agent in agents]}
    )
    assert made.status_code == 201, made.text
    return made.json()


async def _clear(client: httpx.AsyncClient) -> None:
    """Every chat, team and agent gone, so that the next test starts as a new home."""
    for chat in (await client.get("/api/threads")).json():
        await client.request("DELETE", "/api/threads", json={"ids": [chat["id"]]})
    for team in (await client.get("/api/teams")).json():
        assert (await client.delete(f"/api/teams/{team['record']['id']}")).status_code == 204
    for row in (await client.get("/api/agents")).json():
        if row["record"]["id"] != "dot":
            assert (await client.delete(f"/api/agents/{row['record']['id']}")).status_code == 204


async def _chat(client: httpx.AsyncClient, manager: RunManager, team: JsonObject, goal: str) -> JsonObject:
    """A message of the owner's to the team, the run it starts once it has ended."""
    MODEL.script = ScriptedProvider(_PROVIDER, [ANSWER])
    started = await client.post("/api/runs", json={"goal": goal, "mode": "chat", "team_id": team["id"]})
    assert started.status_code == 201, started.text
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(started.json()["id"])
    return started.json()


async def _own_chat(runtime: Runtime, client: httpx.AsyncClient, manager: RunManager, agent: JsonObject) -> None:
    """A chat of the bot's own with the owner, who has read it: a bot of a team without one stands in no list of chats
    (item 3808)."""
    MODEL.script = ScriptedProvider(_PROVIDER, [ANSWER])
    started = await client.post("/api/runs", json={"goal": "Hello", "mode": "chat", "agent_id": agent["id"]})
    assert started.status_code == 201, started.text
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(started.json()["id"])
    await runtime.store.see_thread(started.json()["thread_id"], True)


async def _open(browser: Browser, client: httpx.AsyncClient, route: str, width: int, phone: bool = False) -> Page:
    context: BrowserContext = await browser.new_context(
        viewport={"width": width, "height": 900},
        reduced_motion="reduce",
        is_mobile=phone,
        has_touch=phone,
    )
    page: Page = await context.new_page()
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    await page.goto(ui_url(host, port, TOKEN))
    await page.goto(f"http://{host}:{port}/#{route}")
    return page


async def _launch(runtime: Runtime) -> tuple[Any, Browser]:
    playwright = await async_playwright().start()
    return playwright, await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)


async def test_bots_and_group_chats_share_one_ordered_grid_on_desktop_and_phone(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    agents: list[JsonObject] = [
        await _agent(client, f"Agent {number}", "Finds the sources of a claim and writes down what each one says")
        for number in range(1, 9)
    ]
    for agent in agents:
        await _own_chat(runtime, client, manager, agent)
    desk: JsonObject = await _team(client, "Research desk", "Finds sources and checks them", agents[:6])
    pair: JsonObject = await _team(client, "Night pair", "Answers what came in at night", agents[6:])
    await _chat(client, manager, desk, "Check the claims in the launch post")
    playwright, browser = await _launch(runtime)
    try:
        page: Page = await _open(browser, client, "/agents", 1280)
        teams: Locator = page.locator(".owned-team")
        await expect(teams).to_have_count(2)
        owned: Locator = page.get_by_role("region", name="Bots and group chats")
        cards: Locator = owned.locator(".chat-owners-grid > a")
        await expect(cards).to_have_count(11)
        await expect(cards.nth(0)).to_have_attribute("data-agent", "dot")
        await expect(cards.nth(1)).to_have_attribute("data-owned-team", str(desk["id"]))
        # The team with no chat was made after every bot's chat: it stands where it was made, above them.
        await expect(cards.nth(2)).to_have_attribute("data-owned-team", str(pair["id"]))
        # A card names the team and what it is for; the faces of six agents are four and the rest counted, those of two
        # are two; its newest chat is the title of its chat, and a team with none says so.
        first: Locator = page.locator(f".owned-team[data-owned-team='{desk['id']}']")
        second: Locator = page.locator(f".owned-team[data-owned-team='{pair['id']}']")
        await expect(first.locator(".owned-team-name")).to_have_text("Research desk")
        await expect(first.locator(".owned-team-purpose")).to_have_text("Finds sources and checks them")
        await expect(first.locator(".face-stack .avatar")).to_have_count(4)
        await expect(first.locator(".face-stack-more")).to_have_text("+2")
        await expect(first.locator(".owned-team-count")).to_have_text("6 bots")
        await expect(first.locator(".agent-card-chat-title")).to_have_text("Check the claims in the launch post")
        await expect(second.locator(".face-stack .avatar")).to_have_count(2)
        await expect(second.locator(".face-stack-more")).to_have_count(0)
        await expect(second.locator(".agent-card-chat-title")).to_have_text("No chats yet")
        # Both card kinds fit the same grid, with the original bot text and the group faces preserved.
        grid: dict[str, Any] = await page.evaluate(_GRID, ".chat-owners-grid > a")
        assert grid["count"] == 11 and 2 <= grid["across"] <= 4 and grid["columns"] == grid["across"], grid
        assert grid["tallest"] < 160 and grid["sideways"] <= 0, grid
        # Every bot card keeps the height it had before the group cards shared the grid.
        bot_heights: list[float] = await page.locator(".agent-card[data-agent]").evaluate_all(
            "cards => cards.map((card) => card.getBoundingClientRect().height)"
        )
        assert bot_heights and max(bot_heights) < 140, bot_heights
        card: Locator = page.locator(".agent-card[data-agent]").nth(1)
        assert await card.locator(".agent-card-title").evaluate(_ONE_LINE)
        assert await card.locator(".agent-card-role").evaluate(_ONE_LINE)
        # Pins at the sidebar carry over to the grid when switching to the Bots page.
        origin: str = page.url.split("#")[0]
        await page.goto(f"{origin}#/runs")
        # The team with no chat now stands above the bots, so the bots' rows wait under Show more.
        await page.locator(".side-show-more").click()
        sidebar_bots: Locator = page.locator(".side-bot[data-bot]:not([data-bot='dot'])")
        await expect(sidebar_bots.first).to_be_visible()
        pinned_id: str | None = await sidebar_bots.first.get_attribute("data-bot")
        assert pinned_id is not None
        pinned_bot: Locator = page.locator(f".side-bot[data-bot='{pinned_id}']")
        await pinned_bot.click(button="right")
        await page.get_by_role("menuitem", name="Pin", exact=True).click()
        await page.goto(f"{origin}#/agents")
        await expect(cards.nth(1)).to_have_attribute("data-agent", pinned_id)
        await page.goto(f"{origin}#/runs")
        await pinned_bot.click(button="right")
        await page.get_by_role("menuitem", name="Unpin", exact=True).click()
        await page.goto(f"{origin}#/agents")
        await expect(cards.nth(1)).to_have_attribute("data-owned-team", str(desk["id"]))
        await page.screenshot(path=tmp_path / "agents-1280.png", full_page=True)
        await first.click()
        await expect(page).to_have_url(f"{page.url.split('#')[0]}#/teams/{desk['id']}")
        await page.context.close()

        phone: Page = await _open(browser, client, "/agents", 390, phone=True)
        await expect(phone.locator(".owned-team")).to_have_count(2)
        narrow: dict[str, Any] = await phone.evaluate(_GRID, ".chat-owners-grid > a")
        assert narrow["count"] == 11 and narrow["across"] == 1 and narrow["columns"] == 1, narrow
        assert narrow["widest"] <= 390 and narrow["sideways"] <= 0, narrow
        await expect(phone.locator(".chat-owners-grid > a").nth(1)).to_have_attribute(
            "data-owned-team", str(desk["id"])
        )
        await phone.screenshot(path=tmp_path / "agents-390.png", full_page=True)
        await phone.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)


async def test_use_team_puts_the_team_in_the_chat_grid_and_a_second_use_keeps_its_one_card(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    playwright, browser = await _launch(runtime)
    try:
        page: Page = await _open(browser, client, "/agents", 1280)
        await expect(page.locator(".owned-team")).to_have_count(0)
        await expect(
            page.get_by_role("region", name="Bots and group chats").locator(".agent-card").first
        ).to_be_visible()
        gallery: Locator = page.locator(".team-card[data-team='content']")
        use: Locator = gallery.get_by_role("button", name="Use the team Content team")
        await use.click()
        await expect(
            page.locator(".toast.ok", has_text="Content team is in your list of bots and group chats.")
        ).to_be_visible()
        card: Locator = page.locator(".owned-team")
        await expect(card).to_have_count(1)
        await expect(card.locator(".owned-team-name")).to_have_text("Content team")
        await expect(card.locator(".face-stack .avatar")).to_have_count(2)
        await expect(gallery.locator(".team-added")).to_have_text("In your teams")
        await use.click()
        await expect(
            page.locator(".toast.ok", has_text="You have every bot of the Content team already.")
        ).to_be_visible()
        await expect(card).to_have_count(1)
        assert len((await client.get("/api/teams")).json()) == 1
        await page.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)


async def test_a_message_to_a_team_starts_a_run_in_a_chat_with_the_team_which_the_sidebar_and_the_bar_name(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    scout: JsonObject = await _agent(client, "Scout", "Finds and checks sources")
    writer: JsonObject = await _agent(client, "Writer", "Writes the copy")
    desk: JsonObject = await _team(client, "Desk", "Writes a report with sources", [scout, writer])
    playwright, browser = await _launch(runtime)
    try:
        page: Page = await _open(browser, client, f"/teams/{desk['id']}", 1280)
        await expect(page.get_by_role("heading", level=1)).to_have_text("Desk")
        await expect(page.locator(".team-who .home-name")).to_have_text("Desk")
        await expect(page.locator(".team-who .home-greeting")).to_have_text("Writes a report with sources")
        await expect(page.locator(".team-roster li")).to_have_text(["Scout", "Writer"])
        await expect(page.locator(".team-who .face-stack .avatar")).to_have_count(2)
        await expect(page).to_have_title("Desk · Bots · Dot")
        message: Locator = page.locator("textarea[aria-label='Message']")
        # The empty box asks the team as it asks a bot (item 2015, DotNext's words).
        await expect(message).to_have_attribute("placeholder", "Ask Desk")
        await expect(page.locator(".team-empty")).to_have_count(0)
        MODEL.script = ScriptedProvider(_PROVIDER, [ANSWER, ANSWER])
        await message.fill("Write the report on the launch")
        async with page.expect_response(
            lambda response: response.url.endswith("/api/runs") and response.request.method == "POST"
        ) as sent:
            await message.press("Enter")
        run: JsonObject = await (await sent.value).json()
        await expect(page).to_have_url(f"{page.url.split('#')[0]}#/runs/{run['id']}")
        # A run of Dot's, in a thread of the team, that was told it leads the team.
        assert run["agent_id"] is None
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(run["id"])
        detail: JsonObject = (await client.get(f"/api/runs/{run['id']}")).json()
        assert detail["team"] == {"id": desk["id"], "name": "Desk", "agents": [scout["id"], writer["id"]]}
        head: str = next(m.content for m in MODEL.requests[-1].messages if m.role == "system")
        assert head.startswith('You lead the team "Desk"') and "  - Scout: Finds and checks sources" in head, head[:300]
        # The chat's bar and the sidebar's row name the team, each with its badge (items 1327 and 1329).
        await expect(page.locator(".stage-title .stage-name")).to_have_text("Desk")
        await expect(page.locator(".stage-title .stage-badge")).to_have_attribute("data-code", "DE")
        row: Locator = page.locator("#sidebar a.side-run", has_text="Write the report on the launch")
        await expect(row.locator(".side-agent")).to_have_text("Desk")
        await expect(row.locator(".side-chat-team")).to_have_count(0)
        await expect(row.locator(".side-badge-face")).to_have_attribute("data-actor", desk["id"])
        await expect(page.locator(f"#panel-run-details a[href='#/teams/{desk['id']}']")).to_have_count(1)
        await page.screenshot(path=tmp_path / "team-chat-1280.png")
        # The chat's next message, typed in the chat's own box, is told the team too.
        await expect(page.locator(".bubble.live")).to_have_count(0)
        follow: Locator = page.locator(".composer textarea").first
        await follow.fill("Make it shorter")
        async with page.expect_response(
            lambda response: response.url.endswith("/api/runs") and response.request.method == "POST"
        ) as again:
            await follow.press("Enter")
        second: JsonObject = await (await again.value).json()
        assert second["thread_id"] == run["thread_id"] and second["agent_id"] is None
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(second["id"])
        later: str = next(m.content for m in MODEL.requests[-1].messages if m.role == "system")
        assert later.startswith('You lead the team "Desk"'), later[:200]
        # An agent the owner puts in the chat answers as itself: the row wears its face, as the chat's page does, even
        # when the page sees only the end of its run (its stream was away while it ran): the team's faces are not
        # kept for it.
        await page.context.set_offline(True)
        MODEL.script = ScriptedProvider(_PROVIDER, [ANSWER])
        asked = await client.post(
            "/api/runs",
            json={
                "goal": "Scout, one more source",
                "mode": "chat",
                "thread_id": run["thread_id"],
                "agent_id": scout["id"],
            },
        )
        assert asked.status_code == 201, asked.text
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(asked.json()["id"])
        await page.context.set_offline(False)
        await expect(row.locator(".side-agent")).to_have_text("Scout", timeout=15_000)
        await expect(row.locator(".side-badge-face")).to_have_attribute("data-actor", scout["id"])
        # Start fresh makes the chat an earlier one, and the team's page lists no chat (item 2730).
        assert (await client.post(f"/api/teams/{desk['id']}/fresh")).status_code == 200
        await page.goto(f"{page.url.split('#')[0]}#/teams/{desk['id']}")
        await expect(page.locator("textarea[aria-label='Message']")).to_be_visible()
        await expect(page.locator(".list-row[data-chat]")).to_have_count(0)
        await page.context.close()

        phone: Page = await _open(browser, client, f"/teams/{desk['id']}", 390, phone=True)
        await expect(phone.locator("textarea[aria-label='Message']")).to_be_visible()
        sideways: int = await phone.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert sideways <= 0
        await phone.screenshot(path=tmp_path / "team-390.png", full_page=True)
        await phone.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)


async def _send(page: Page, text: str) -> JsonObject:
    """Type ``text`` in the team page's box and send it: the run it started or reached."""
    box: Locator = page.locator("textarea[aria-label='Message']")
    await box.fill(text)
    async with page.expect_response(
        lambda response: response.url.endswith("/api/runs") and response.request.method == "POST"
    ) as sent:
        await box.press("Enter")
    response = await sent.value
    assert response.status == 201, await response.text()
    return await response.json()


async def test_a_teams_messages_go_on_in_its_main_chat_and_start_fresh_leaves_it_for_a_new_one(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    """Item 2650: a team has one main chat as a bot has (item 2609). Its page's box goes on in it, and Start fresh in
    the group's menu in the sidebar leaves it (the page's bar holds no button): the next message starts the team's new
    main chat, and the old chat stays among the team's chats."""
    scout: JsonObject = await _agent(client, "Scout", "Finds and checks sources")
    desk: JsonObject = await _team(client, "Desk", "Writes a report with sources", [scout])
    playwright, browser = await _launch(runtime)
    try:
        page: Page = await _open(browser, client, f"/teams/{desk['id']}", 1280)
        base: str = page.url.split("#")[0]
        await expect(page.locator("textarea[aria-label='Message']")).to_be_visible()
        # The page is an empty chat's screen: no button in its bar, nothing under the box, with a chat or without.
        await expect(page.locator(".agent-conversation")).to_have_count(0)
        await expect(page.locator(".stage-tools button")).to_have_count(0)
        row: Locator = page.locator(f".side-team[data-team='{desk['id']}']")
        menu: Locator = page.get_by_role("menu", name="Desk", exact=True)
        start_fresh: Locator = menu.get_by_role("menuitem", name="Start fresh")
        await row.click(button="right")
        # No main chat yet: nothing to leave.
        await expect(menu).to_be_visible()
        await expect(start_fresh).to_have_count(0)
        await page.keyboard.press("Escape")
        MODEL.script = ScriptedProvider(_PROVIDER, [ANSWER, ANSWER, ANSWER])
        first: JsonObject = await _send(page, "Write the report on the launch")
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(first["id"])
        teams: list[JsonObject] = (await client.get("/api/teams")).json()
        assert [team["home"]["id"] for team in teams if team["record"]["id"] == desk["id"]] == [first["thread_id"]]

        await page.goto(f"{base}#/teams/{desk['id']}")
        await expect(page.locator(".agent-conversation")).to_have_count(0)
        second: JsonObject = await _send(page, "Add the sources")
        assert second["thread_id"] == first["thread_id"], "the box goes on in the team's main chat"
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(second["id"])

        await page.goto(f"{base}#/teams/{desk['id']}")
        await row.click(button="right")
        await start_fresh.click()
        await expect(page.locator(".toast", has_text="Your next message to Desk starts a fresh chat")).to_be_visible()
        await row.click(button="right")
        await expect(menu).to_be_visible()
        await expect(start_fresh).to_have_count(0)
        await page.keyboard.press("Escape")
        assert (await client.get(f"/api/teams/{desk['id']}")).json()["home"] is None
        third: JsonObject = await _send(page, "Plan the next report")
        assert third["thread_id"] != first["thread_id"], "after Start fresh the next message starts a new chat"
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(third["id"])
        detail: JsonObject = (await client.get(f"/api/teams/{desk['id']}")).json()
        assert detail["home"]["id"] == third["thread_id"]
        # The page lists no chats (item 2730): the old one stays among the team's chats, out of its page.
        await page.goto(f"{base}#/teams/{desk['id']}")
        await expect(page.locator(".team-home [data-section='chats']")).to_have_count(0)
        assert {chat["id"] for chat in detail["chats"]} == {first["thread_id"], third["thread_id"]}
        await page.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)


async def test_a_team_page_has_the_sections_of_an_agents_page_in_their_order_each_of_the_team(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """Item 2289: a team's page has an agent's sections under its box, and no list of its chats (item 2730); item 2734
    took the work section off both pages, and the empty chat's screen of both (the owner's ask) has no Routines section
    either: a schedule of the team's chats shows in Settings alone. Shots of an agent's page and the team's, wide and on
    a phone, light and dark."""
    scout: JsonObject = await _agent(client, "Scout", "Finds and checks sources")
    writer: JsonObject = await _agent(client, "Writer", "Writes the copy")
    desk: JsonObject = await _team(client, "Desk", "Writes a report with sources", [scout, writer])
    chat: JsonObject = await _chat(client, manager, desk, "Plan the launch")
    later: float = time.time() + 86_400
    await runtime.store.add_schedule(
        "Friday digest", "0 9 * * 5", None, "Write the digest", "task", later, UNSET_OPTIONS, chat["thread_id"], True
    )
    await runtime.store.add_schedule(
        "Dot's own check", "0 8 * * *", None, "Check", "task", later, UNSET_OPTIONS, None, True
    )
    playwright, browser = await _launch(runtime)
    try:
        for width, scheme in ((1280, "light"), (390, "light"), (1280, "dark"), (390, "dark")):
            page: Page = await _open(browser, client, f"/agents/{scout['id']}", width, phone=width < 500)
            await page.emulate_media(color_scheme=scheme)
            await expect(page.locator(".agent-sections")).to_have_count(1)
            await expect(page.locator(".agent-sections [data-section='work']")).to_have_count(0)
            await expect(page.locator("[data-section='schedules']")).to_have_count(0)
            await page.screenshot(path=tmp_path / f"agent-{width}-{scheme}.png", full_page=True)
            await page.goto(f"{page.url.split('#')[0]}#/teams/{desk['id']}")
            await expect(page.locator(".team-top")).to_be_visible()
            await expect(page.locator(".team-home .agent-sections")).to_have_count(0)
            await expect(page.locator("[data-section='schedules']")).to_have_count(0)
            sideways: int = await page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert sideways <= 0, width
            await page.screenshot(path=tmp_path / f"team-{width}-{scheme}.png", full_page=True)
            await page.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)
        for schedule in (await client.get("/api/schedules")).json():
            assert (await client.delete(f"/api/schedules/{schedule['record']['id']}")).status_code in (200, 204)


async def test_a_team_with_no_agent_left_says_so_and_takes_no_message_until_the_owner_gives_it_one(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    lone: JsonObject = await _agent(client, "Lone", "Works alone")
    other: JsonObject = await _agent(client, "Other", "Fills in")
    team: JsonObject = await _team(client, "Solo", "One agent", [lone])
    assert (await client.delete(f"/api/agents/{lone['id']}")).status_code == 204
    playwright, browser = await _launch(runtime)
    try:
        page: Page = await _open(browser, client, f"/teams/{team['id']}", 1280)
        note: Locator = page.locator(".team-empty")
        await expect(note).to_contain_text("no bots left")
        await expect(page.locator("textarea[aria-label='Message']")).to_have_count(0)
        await expect(page.locator(".team-roster")).to_have_count(0)
        # The refusal is the daemon's too: no chat starts with a team that has no agent.
        refused = await client.post("/api/runs", json={"goal": "Anyone?", "mode": "chat", "team_id": team["id"]})
        assert refused.status_code == 422, refused.text
        await page.goto(f"{page.url.split('#')[0]}#/agents")
        await expect(page.locator(".owned-team .owned-team-count")).to_have_text("No bots left")
        await page.go_back()
        # Edit puts an agent of the owner's in, and the box comes back.
        await note.get_by_role("button", name="Edit").click()
        editor: Locator = page.locator(".team-editor")
        await expect(editor.get_by_role("button", name="Save changes")).to_be_disabled()
        await editor.locator(f".team-pick[data-agent='{other['id']}'] input").check()
        await editor.get_by_role("button", name="Save changes").click()
        await expect(page.locator("textarea[aria-label='Message']")).to_be_visible()
        await expect(page.locator(".team-roster li")).to_have_text(["Other"])
        await expect(page.locator(".team-empty")).to_have_count(0)
        await page.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)


async def test_a_team_page_that_is_open_while_the_team_changes_follows_it_at_the_next_run(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    lone: JsonObject = await _agent(client, "Lone", "Works alone")
    other: JsonObject = await _agent(client, "Other", "Fills in")
    team: JsonObject = await _team(client, "Solo", "One agent", [lone])
    playwright, browser = await _launch(runtime)
    try:
        page: Page = await _open(browser, client, f"/teams/{team['id']}", 1280)
        message: Locator = page.locator("textarea[aria-label='Message']")
        await expect(message).to_be_visible()
        # The last agent goes, in another window: the page says so once something moves, and takes the box away.
        assert (await client.delete(f"/api/agents/{lone['id']}")).status_code == 204
        MODEL.script = ScriptedProvider(_PROVIDER, [ANSWER, ANSWER])
        started = await client.post("/api/runs", json={"goal": "Something else", "mode": "chat"})
        assert started.status_code == 201, started.text
        await expect(page.locator(".team-empty")).to_contain_text("no bots left")
        await expect(message).to_have_count(0)
        # An agent is put in, in another window: the next run brings the box back, and the agent's name.
        changed = await client.put(
            f"/api/teams/{team['id']}", json={"name": "Solo", "purpose": "One agent", "agents": [other["id"]]}
        )
        assert changed.status_code == 200, changed.text
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(started.json()["id"])
        again = await client.post("/api/runs", json={"goal": "And more", "mode": "chat"})
        assert again.status_code == 201, again.text
        await expect(message).to_be_visible()
        await expect(page.locator(".team-empty")).to_have_count(0)
        await expect(page.locator(".team-roster li")).to_have_text(["Other"])
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(again.json()["id"])
        await page.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)


async def test_a_removed_team_leaves_its_agents_and_its_chats_and_its_page_says_it_is_gone(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    scout: JsonObject = await _agent(client, "Scout", "Finds sources")
    team: JsonObject = await _team(client, "Desk", "Writes", [scout])
    run: JsonObject = await _chat(client, manager, team, "Write the launch report")
    playwright, browser = await _launch(runtime)
    try:
        page: Page = await _open(browser, client, f"/teams/{team['id']}", 1280)
        await expect(page.locator(".stage-tools button")).to_have_count(0)
        await page.locator(f".side-team[data-team='{team['id']}']").click(button="right")
        await page.get_by_role("menu", name="Desk").get_by_role("menuitem", name="Remove…").click()
        dialog: Locator = page.locator("dialog.modal")
        await expect(dialog).to_contain_text("Its bots stay yours")
        await dialog.get_by_role("button", name="Remove").click()
        await expect(page).to_have_url(f"{page.url.split('#')[0]}#/settings/agents")
        await expect(page.locator(".toast.ok", has_text="Desk removed")).to_be_visible()
        await expect(page.locator(".owned-team")).to_have_count(0)
        await expect(page.locator(f".agent-card[data-agent='{scout['id']}']")).to_have_count(1)
        assert (await client.get(f"/api/teams/{team['id']}")).status_code == 404
        # The chat stays in the list, as a chat with Dot: no team's name, no faces of its agents.
        row: Locator = page.locator("#sidebar a.side-run", has_text="Write the launch report")
        await expect(row).to_have_count(1)
        await expect(row.locator(".side-agent")).to_have_text("Dot")
        await expect(row.locator(".team-duo")).to_have_count(0)
        # The team's page, asked for again, says it is gone and where its parts are.
        await page.goto(f"{page.url.split('#')[0]}#/teams/{team['id']}")
        await expect(page.locator(".team-gone")).to_contain_text("This team is gone")
        await expect(page.locator("textarea[aria-label='Message']")).to_have_count(0)
        await page.goto(f"{page.url.split('#')[0]}#/runs/{run['id']}")
        await expect(page.locator(".stage-title .stage-name")).not_to_have_text("Desk")
        await expect(page.locator(".stage-title .team-duo")).to_have_count(0)
        await page.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)


async def test_agents_picked_on_their_cards_make_a_team_in_the_order_picked(
    runtime: Runtime, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """Item 867, the owner's ask: "kendimiz agents sayfasından ajanları seçerek bir takım oluşturabilelim". Select
    turns the cards of the owner's agents into boxes to tick (Dot's own is none), the bar under the grid counts them,
    and Make a team opens the form with them ticked, first, in the order picked; Cancel leaves the cards as links."""
    scout: JsonObject = await _agent(client, "Scout", "Finds sources")
    writer: JsonObject = await _agent(client, "Writer", "Writes copy")
    checker: JsonObject = await _agent(client, "Checker", "Checks facts")
    playwright, browser = await _launch(runtime)
    try:
        page: Page = await _open(browser, client, "/agents", 1280)
        mine: Locator = page.get_by_role("region", name="Bots and group chats")
        await mine.get_by_role("button", name="Select").click()
        bar: Locator = page.get_by_role("region", name="Bots picked for a team")
        await expect(bar).to_contain_text("Tick the bots of the team")
        await expect(bar.get_by_role("button", name="Make a team")).to_be_disabled()
        await expect(mine.get_by_role("checkbox")).to_have_count(3)
        await mine.locator(f".agent-card[data-agent='{checker['id']}']").click()
        await mine.locator(f".agent-card[data-agent='{scout['id']}']").click()
        await expect(mine.locator(f".agent-card[data-agent='{checker['id']}']")).to_have_attribute(
            "aria-checked", "true"
        )
        await expect(bar).to_contain_text("2 bots picked")
        # Picking stays on the page: no card led away.
        await expect(page).to_have_url(re.compile(r"#/settings/agents$"))
        await page.screenshot(path=str(tmp_path / "picking.png"))
        await bar.get_by_role("button", name="Make a team").click()
        editor: Locator = page.locator(".team-editor")
        await expect(editor.locator(".team-pick .team-pick-name")).to_have_text(["Checker", "Scout", "Writer"])
        await expect(editor.locator(f".team-pick[data-agent='{checker['id']}'] input")).to_be_checked()
        await expect(editor.locator(f".team-pick[data-agent='{writer['id']}'] input")).not_to_be_checked()
        await editor.get_by_label("Name").fill("Fact desk")
        await editor.get_by_role("button", name="Create team").click()
        await expect(page.get_by_role("heading", level=1)).to_have_text("Fact desk")
        made: JsonObject = (await client.get("/api/teams")).json()[0]["record"]
        assert made["agents"] == [checker["id"], scout["id"]]
        # Back on the page, Select and Cancel leave the cards as links again.
        await page.goto(page.url.split("#")[0] + "#/agents")
        await mine.get_by_role("button", name="Select").click()
        await bar.get_by_role("button", name="Cancel").click()
        await expect(mine.get_by_role("checkbox")).to_have_count(0)
        await expect(bar).to_be_hidden()
        await page.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)


async def test_new_team_puts_the_owners_agents_together_and_edit_changes_its_name_purpose_and_agents(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    scout: JsonObject = await _agent(client, "Scout", "Finds sources")
    writer: JsonObject = await _agent(client, "Writer", "Writes copy")
    checker: JsonObject = await _agent(client, "Checker", "Checks facts")
    playwright, browser = await _launch(runtime)
    try:
        page: Page = await _open(browser, client, "/agents", 1280)
        # New team is under the page's "…" (item 1136).
        await page.get_by_role("button", name="More actions").click()
        await page.get_by_role("menuitem", name="New team").click()
        editor: Locator = page.locator(".team-editor")
        await expect(editor.get_by_role("button", name="Create team")).to_be_disabled()
        await editor.get_by_label("Name").fill("Night desk")
        await editor.get_by_label("Purpose").fill("Answers what came in at night")
        await editor.locator(f".team-pick[data-agent='{checker['id']}'] input").check()
        await editor.locator(f".team-pick[data-agent='{scout['id']}'] input").check()
        await editor.get_by_role("button", name="Create team").click()
        await expect(page.get_by_role("heading", level=1)).to_have_text("Night desk")
        made: JsonObject = (await client.get("/api/teams")).json()[0]["record"]
        assert (made["name"], made["purpose"], made["ready_team"]) == (
            "Night desk",
            "Answers what came in at night",
            None,
        )
        # The agents go in the order the form lists them, which is the order of the agents the owner has.
        assert made["agents"] == [scout["id"], checker["id"]]
        # Edit: the agents the team has are first, the others after them; one taken out, one put in, the name changed.
        await page.goto(f"{page.url.split('#')[0]}#/teams/{made['id']}/edit")
        edit: Locator = page.locator(".team-editor")
        await expect(edit.locator(".team-pick")).to_have_count(3)
        await expect(edit.locator(".team-pick .team-pick-name")).to_have_text(["Scout", "Checker", "Writer"])
        await edit.get_by_label("Name").fill("Day desk")
        await edit.locator(f".team-pick[data-agent='{scout['id']}'] input").uncheck()
        await edit.locator(f".team-pick[data-agent='{writer['id']}'] input").check()
        await edit.get_by_role("button", name="Save changes").click()
        await expect(page.get_by_role("heading", level=1)).to_have_text("Day desk")
        await expect(page.locator(".team-roster li")).to_have_text(["Checker", "Writer"])
        changed: JsonObject = (await client.get(f"/api/teams/{made['id']}")).json()["record"]
        assert (changed["name"], changed["agents"]) == ("Day desk", [checker["id"], writer["id"]])
        # Cancel leaves the team as it is.
        await page.goto(f"{page.url.split('#')[0]}#/teams/{made['id']}/edit")
        await page.locator(".team-editor").get_by_label("Name").fill("Never saved")
        await page.locator(".team-editor").get_by_role("button", name="Cancel").click()
        await expect(page.get_by_role("heading", level=1)).to_have_text("Day desk")
        assert (await client.get(f"/api/teams/{made['id']}")).json()["record"]["name"] == "Day desk"
        await page.context.close()
    finally:
        await browser.close()
        await playwright.stop()
        await _clear(client)
