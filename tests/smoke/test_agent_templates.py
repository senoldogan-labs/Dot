"""Templates and agent files (item 315, after Grok's): each of the templates becomes an agent in one click, with
the template's role, instructions, tools and face; an agent's page saves it as a file that holds its profile and
nothing else, and refuses to while its words hold what looks like a key; Import in another home makes the same agent,
and refuses a file that names tools that home lacks, saying which. Two real daemons, one home after the other, in
Chrome, wide and on a phone."""

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, Download, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.agent.template_catalogue import catalogue
from dotagent.agent.templates import TEAMS, TEMPLATES, AgentTeam, AgentTemplate
from dotagent.config import load_default_config
from dotagent.core.paths import env_file_path
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import AgentRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "MARKER-agent-templates-token"
WAIT_S: float = 30.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
# Secrets no file of an agent may carry: a key known by its form, and one this home holds in its .env, whatever its
# form.
FORMED_KEY: str = "MARKER- sk-0123456789abcdefghij"
HELD_SECRET: str = "MARKER-held-by-this-home-0123"
# What makes an agent the same agent in another home.
PROFILE: tuple[str, ...] = (
    "name",
    "role",
    "instructions",
    "effort",
    "approvals",
    "tools",
    "look",
    "refuses",
)
STRANGE_TOOL: str = "made_up_tool"
# The tools that would reach Mail, Messages or a terminal on their own.
DRIVERS: frozenset[str] = frozenset({"shell", "terminal_open", "terminal_send", "apple_script", "desktop_act"})
_AGENT_URL: re.Pattern[str] = re.compile(r"#/agents/[^/]+$")
# The titles of the Import and Export buttons, their names on a phone, where their labels hide.
IMPORT_TITLE: str = "Make a bot from a file exported from Dot"
EXPORT_TITLE: str = "Save the bot as a file, to import into another Dot"


async def _more(page: Page) -> None:
    """Open the "…" of an agent's page, which holds Export among its choices (item 993)."""
    await page.locator(".stage-tools").get_by_role("button", name=re.compile(r"^More for ")).click()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _daemon(
    login_env: dict[str, str], turns: Sequence[ScriptedTurn], *, desktop: bool = True
) -> AsyncIterator[tuple[Runtime, str]]:
    """The daemon in the home of the environment, served at the address it yields, its models answering ``turns`` in
    order. ``desktop`` says whether the Mac's own tools are registered, which ``[desktop] enabled`` in the configuration
    turns off; the eval configuration leaves them off (425)."""
    config = eval_config(load_default_config())
    config = config.model_copy(update={"desktop": config.desktop.model_copy(update={"enabled": desktop})})
    runtime: Runtime = await open_runtime(config, login_env)
    try:
        await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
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
            yield runtime, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


# How long the agents page may take to boot and show its ready-made agents on a loaded runner (item 1115).
_BOOTED_MS: int = 30_000


async def _open(browser: Browser, address: str, route: str, width: int, scheme: Literal["light", "dark"]) -> Page:
    page: Page = await browser.new_page(
        viewport={"width": width, "height": 900}, color_scheme=scheme, reduced_motion="reduce"
    )
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    await page.goto(ui_url(host, port, TOKEN))
    await page.goto(f"{address}/#{route}")
    # The page boots before it reads anything: about two hundred modules, then its proof and its first reads. Under the
    # gate's four workers that took 7 to 14 s to the first read of the templates (measured 2026-11-10, item 1115), past
    # the 5 s of an expect, which the gate's 2026-11-09 and 2026-11-10 runs and six runs at once here failed on with no
    # card drawn. The page is waited for as it shows its ready-made agents, then each test asks what it asks.
    await expect(page.locator(".template-card").first).to_be_attached(timeout=_BOOTED_MS)
    return page


async def _skip_setup(page: Page, template: AgentTemplate) -> None:
    """Skip the questions a template asks at Use (item 876), so that its agent is made as the template has it."""
    if template.questions:
        await page.get_by_role("dialog").get_by_role("button", name="Skip").click()


async def _singles(page: Page) -> None:
    """Show the single agents of the ready-made ones, which the page shows after its teams (item 509)."""
    await (
        page.get_by_role("group", name="Ready-made bots").get_by_role("button", name=re.compile("^Single bots")).click()
    )


def _hold_secret() -> None:
    """Give the home of the environment a secret in its .env, as an API key the owner saved."""
    env_file_path().write_text(f"DOT_TEST_SECRET={HELD_SECRET}\n", encoding="utf-8")


def _profile(record: AgentRecord) -> JsonObject:
    dumped: JsonObject = record.model_dump(mode="json")
    return {field: dumped[field] for field in PROFILE}


# Resolves once nothing on the page has scrolled for 300 ms.
_STILL: str = (
    "() => new Promise((done) => { const again = () => { clearTimeout(wait); wait = setTimeout(end, 300); };"
    " const end = () => { removeEventListener('scroll', again, true); done(); }; let wait = setTimeout(end, 300);"
    " addEventListener('scroll', again, true); })"
)


async def _import_opens_a_chooser(page: Page) -> None:
    """Import an agent, under the Agents page's "…" (item 1136), asks for a file. Pressed from the keyboard once the
    page stands still: a scroll closes the menu, and the scroll that brings a button into view is told later."""
    more: Locator = page.get_by_role("button", name="More actions")
    await more.scroll_into_view_if_needed()
    await page.evaluate(_STILL)
    # The wait for the chooser starts before the menu opens. Playwright asks for choosers without waiting for the answer
    # (`updateSubscription` is sent with no reply): a key pressed at once could reach the page before Chrome was told to
    # hand the chooser over, and the chooser then went to headless Chrome, which shows none (CI, 2026-11-09 to 11-12).
    # The checks of the menu in between are round trips to the same page, after which the hand-over is in place.
    async with page.expect_file_chooser() as choosing:
        await more.focus()
        await page.keyboard.press("Enter")
        menu: Locator = page.get_by_role("menu", name="More actions")
        await expect(menu.get_by_role("menuitem", name="New team")).to_be_focused()
        await page.keyboard.press("ArrowDown")
        await expect(menu.get_by_title(IMPORT_TITLE)).to_be_focused()
        await page.keyboard.press("Enter")
    await (await choosing.value).set_files([])


async def _import(page: Page, file: Path) -> None:
    """Import ``file`` through the Agents page's file field, the one Import an agent opens (`_import_opens_a_chooser`
    shows that it opens a chooser)."""
    await page.get_by_label("Bot file").set_input_files(file)


def _toast(page: Page, kind: Literal["ok", "error"], words: str | re.Pattern[str]) -> Locator:
    """The toast of ``kind`` that says ``words``, among the ones still shown."""
    return page.locator(f".toast.{kind}", has_text=words)


def _counted(count: int) -> re.Pattern[str]:
    """A label that carries ``count`` as a number of its own, in whatever words and brackets it sets around it."""
    return re.compile(rf"(?<!\d){count}(?!\d)")


async def _inside_the_window(page: Page, locator: Locator) -> None:
    """``locator`` lies within the window's width: nothing of it runs past the right edge."""
    box = await locator.bounding_box()
    viewport = page.viewport_size
    assert box is not None and viewport is not None
    assert box["x"] + box["width"] <= viewport["width"], (box, viewport)


async def _overflow(page: Page) -> int:
    """How far the page reaches past the window's right edge, in pixels."""
    reach: int = await page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    return reach


@pytest.mark.browser
async def test_a_home_that_cannot_list_its_tools_says_so_on_the_cards_and_marks_nothing_it_does_not_know(
    login_env: dict[str, str],
) -> None:
    """When ``GET /api/tools`` fails the cards cannot tell which tools this home lacks. They say that, above the
    templates, instead of listing every name as if it were available (item 425)."""
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, (), desktop=False) as (runtime, address), async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                page = await browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
                await page.route("**/api/tools", lambda route: route.fulfill(status=500, body="no"))
                await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
                await expect(page.get_by_role("complementary", name="Sidebar")).to_be_visible()
                # The agents' list fails too, once the app is up (it reads the faces from it as it starts): the teams
                # show, unmarked, and say why (item 512).
                await page.route("**/api/agents", lambda route: route.fulfill(status=500, body="no"))
                await page.goto(f"{address}/#/agents")
                await expect(page.locator(".template-card")).to_have_count(len(TEMPLATES))
                # The teams say that the agents could not be listed, and say it in words.
                await expect(page.locator("[data-teams-agents-unknown]")).to_be_visible()
                await expect(page.locator("[data-teams-agents-unknown]")).not_to_be_empty()
                await expect(page.locator(".team-card")).to_have_count(len(TEAMS))
                await expect(page.locator(".team-yours")).to_have_count(0)
                await _singles(page)
                notice = page.locator("[data-templates-tools-unknown]")
                await expect(notice).to_be_visible()
                await expect(notice).not_to_be_empty()
                # No card claims a tool is missing, and the notice is the one place that says why.
                chief = page.locator('.template-card[data-template="chief-of-staff"]')
                await chief.locator(".template-tools > summary").click()
                await expect(chief.locator(".template-tool-chips .chip.missing")).to_have_count(0)
                await page.close()
            finally:
                await browser.close()


@pytest.mark.browser
async def test_the_catalogue_shows_by_category_with_a_search_and_its_bot_gets_only_the_actions_its_card_lists(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 2286: under Dot's own templates, the catalogue's in a fold per category, drawn when opened, each card with
    where its words come from; a search over both shows the cards that hold it and says when none does; a catalogue
    card's Use makes a bot with the actions the card lists, not every action. On a phone the folds and the search
    fit."""
    entries = catalogue()
    categories: list[str] = list(dict.fromkeys(entry.category for entry in entries))
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, ()) as (runtime, address), async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                page: Page = await _open(browser, address, "/agents", 1280, "light")
                await _singles(page)
                groups: Locator = page.locator(".catalogue-group")
                await expect(groups).to_have_count(len(categories))
                await expect(page.locator(".catalogue-card")).to_have_count(0)
                engineering: list[str] = [entry.id for entry in entries if entry.category == "engineering"]
                fold: Locator = page.locator('.catalogue-group[data-category="engineering"]')
                await expect(fold.locator("summary")).to_have_text(
                    re.compile(rf"engineering.*{len(engineering)}", re.IGNORECASE)
                )
                await fold.locator("summary").click()
                cards: Locator = fold.locator(".catalogue-card")
                await expect(cards).to_have_count(len(engineering))
                chosen = next(entry for entry in entries if entry.id == engineering[0])
                card: Locator = page.locator(f'.catalogue-card[data-template="{chosen.id}"]')
                # The card says where its words come from: the collection, its author and its licence.
                for source in (chosen.source.collection, chosen.source.author, chosen.source.licence):
                    await expect(card.locator(".template-source")).to_contain_text(source)
                await expect(card.locator(".template-source a")).to_have_attribute("href", chosen.source.url)
                await expect(card.locator(".template-tools > summary")).to_have_text(_counted(len(chosen.tools)))
                await page.screenshot(path=tmp_path / "catalogue-1280-light.png", full_page=True)

                search: Locator = page.get_by_role("searchbox", name="Search the ready-made bots")
                await search.fill("mergisi")
                awesome: list[str] = [entry.id for entry in entries if entry.source.author == "mergisi"]
                await expect(page.locator(".catalogue-card:visible")).to_have_count(len(awesome))
                await expect(page.locator(".template-card:visible")).to_have_count(0)
                await search.fill("copy editor")
                await expect(page.locator(".template-card:visible")).to_have_count(1)
                await search.fill("nothing like this anywhere")
                await expect(page.locator("[data-search-nothing]")).to_contain_text("nothing like this anywhere")
                await search.fill("")
                await expect(page.locator(".template-card:visible")).to_have_count(len(TEMPLATES))
                await expect(cards).to_have_count(len(engineering))

                phone: Page = await _open(browser, address, "/agents", 390, "dark")
                await _singles(phone)
                await phone.get_by_role("searchbox", name="Search the ready-made bots").fill("inbox")
                assert await _overflow(phone) <= 0
                await phone.screenshot(path=tmp_path / "catalogue-390-dark.png", full_page=True)
                await phone.close()

                await card.get_by_role("button", name=f"Use the template {chosen.name}").click()
                await expect(page).to_have_url(_AGENT_URL)
                record: AgentRecord = await runtime.store.get_agent(page.url.rpartition("/")[2])
                assert record.tools == chosen.tools, "a catalogue bot gets the actions its card lists"
                assert record.source == chosen.source.url
                await page.close()
            finally:
                await browser.close()


@pytest.mark.browser
async def test_the_ready_made_bots_are_a_click_away_from_where_bots_are_looked_for(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 2327: the owner could not find the ready-made bots, which stood behind the Bots page's Teams pane. The
    sidebar's bots menu, the new bot's dialog and the page's own "…" lead to them: the page on its Bots part, the single
    bots shown and in sight, the search with them. Wide and on a phone."""
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, ()) as (runtime, address), async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width, scheme in ((1280, "light"), (390, "dark")):
                    page: Page = await _open(browser, address, "/agents", width, scheme)
                    await page.goto(f"{address}/#/runs")
                    if width < 860:
                        await page.get_by_role("button", name="Show sidebar").click()
                    await page.get_by_role("button", name="Your bots", exact=True).click()
                    menu: Locator = page.get_by_role("menu", name="Your bots")
                    await menu.get_by_role("menuitem", name="Ready-made bots").click()
                    await expect(page).to_have_url(f"{address}/#/settings/agents?ready=bots")
                    singles: Locator = page.get_by_role("group", name="Ready-made bots").get_by_role(
                        "button", name=re.compile("^Single bots")
                    )
                    await expect(singles).to_have_attribute("aria-pressed", "true")
                    await expect(page.get_by_role("searchbox", name="Search the ready-made bots")).to_be_in_viewport()
                    assert await _overflow(page) <= 0
                    await page.screenshot(path=tmp_path / f"ready-bots-{width}-{scheme}.png")
                    await page.close()
                # The new bot's dialog leads there too, and closes as it does.
                page = await _open(browser, address, "/agents", 1280, "light")
                await page.goto(f"{address}/#/runs")
                await page.get_by_role("button", name="New bot", exact=True).click()
                dialog: Locator = page.get_by_role("dialog")
                await dialog.get_by_role("link", name="Start from a ready-made bot").click()
                await expect(page).to_have_url(f"{address}/#/settings/agents?ready=bots")
                await expect(dialog).to_have_count(0)
                await expect(page.get_by_role("searchbox", name="Search the ready-made bots")).to_be_in_viewport()
                # The page's "…" shows them from its Orders tab.
                await page.get_by_role("button", name="Orders", exact=True).click()
                await page.get_by_role("button", name="More actions").click()
                more: Locator = page.get_by_role("menu", name="More actions")
                await more.get_by_role("menuitem", name="Ready-made bots").click()
                await expect(page.get_by_role("searchbox", name="Search the ready-made bots")).to_be_in_viewport()
                await page.close()
            finally:
                await browser.close()


# What the owner needs (item 2684), and the fast model's answer to it: two bots of the gallery, Dot's own and the
# catalogue's, and a one-job bot with its questions.
NEED: str = "Tell me when my competitors change their prices"
MATCHED: str = json.dumps(
    {
        "picks": [
            {"id": "competitor-watch", "why": "It watches their pricing pages and says what changed."},
            {"id": "gbt-aeo-watch", "why": "It follows how answer engines describe them."},
        ],
        "name": "Price watch",
        "questions": ["Which competitors?", "How often should it look?"],
    }
)


@pytest.mark.browser
async def test_a_sentence_finds_the_bots_that_fit_and_makes_one_for_just_that_job(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 2684: at the head of the single bots, the owner describes what they need and Find bots shows the bots the
    fast model picked, each with why over its own card; Make a bot for just this asks its questions, with a line that
    no password or card number goes there, and opens the new-bot form with the name and with the sentence and the
    answers as what it should do; nothing is made before Create. Wide and on a phone."""
    with scratch_home() as home, eval_environment(home, {}):
        turns: list[ScriptedTurn] = [ScriptedTurn(text=MATCHED, calls=()) for _ in range(2)]
        async with _daemon(login_env, turns) as (runtime, address), async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                phone: Page = await _open(browser, address, "/agents", 390, "dark")
                await _singles(phone)
                await phone.get_by_role("textbox", name="Describe what you need").fill(NEED)
                await phone.get_by_role("button", name="Find bots").click()
                await expect(phone.locator(".need-pick")).to_have_count(2)
                assert await _overflow(phone) <= 0
                await phone.screenshot(path=tmp_path / "need-390-dark.png", full_page=True)
                await phone.close()

                page: Page = await _open(browser, address, "/agents", 1280, "light")
                await _singles(page)
                box: Locator = page.get_by_role("textbox", name="Describe what you need")
                await box.fill(NEED)
                await box.press("Enter")
                picks: Locator = page.locator(".need-pick")
                await expect(picks).to_have_count(2)
                await expect(picks.nth(0)).to_have_attribute("data-template", "competitor-watch")
                await expect(picks.nth(0).locator(".need-why")).to_have_text(
                    "It watches their pricing pages and says what changed."
                )
                await expect(picks.nth(0).locator(".template-card")).to_contain_text("Competitor Watch")
                await expect(picks.nth(1).locator(".catalogue-card")).to_contain_text("AEO Watch")
                await page.screenshot(path=tmp_path / "need-1280-light.png", full_page=True)

                await page.get_by_role("button", name="Make a bot for just this").click()
                questions: Locator = page.get_by_role("dialog", name="A bot for just this")
                await expect(questions).to_contain_text("Never type a password, a code, a card number")
                await questions.get_by_label("Which competitors?").fill("Acme and Globex")
                await questions.get_by_role("button", name="Continue").click()
                form: Locator = page.get_by_role("dialog", name="New bot")
                await expect(form.get_by_label("Name")).to_have_value("Price watch")
                await expect(form.get_by_label("What should it do?")).to_have_value(
                    f"{NEED}\n\nWhich competitors?\nAcme and Globex"
                )
                assert await runtime.store.list_agents() == [], "nothing is made before Create"
                await form.get_by_label("Instructions").fill("Check the pricing pages of Acme and Globex each week.")
                await form.get_by_role("button", name="Create").click()
                await expect(page).to_have_url(_AGENT_URL)
                made: AgentRecord = await runtime.store.get_agent(page.url.rpartition("/")[2])
                assert made.name == "Price watch"
                assert made.role == NEED
                await page.close()
            finally:
                await browser.close()


# A profile as awesome-grokbot writes one (item 2287): its front matter names Slack, which Dot reads in its Chrome.
SHARED_PROFILE: str = """---
name: Brand Pulse
integrations: [Slack]
---

# Brand Pulse

You are Brand Pulse, a Grok Bot that reads public mentions of the brand on the web and drafts a short digest.

## Never
- Do not reply to anyone
"""


async def _open_import(page: Page) -> Locator:
    """Import from text or a link, under the Agents page's "…": its dialog."""
    more: Locator = page.get_by_role("button", name="More actions")
    await more.scroll_into_view_if_needed()
    await page.evaluate(_STILL)
    await more.click()
    await page.get_by_role("menuitem", name="Import from text or a link").click()
    dialog: Locator = page.get_by_role("dialog", name="Import from text or a link")
    await expect(dialog).to_be_visible()
    return dialog


@pytest.mark.browser
async def test_an_imported_profile_opens_the_new_bot_form_as_a_draft_with_only_the_actions_its_job_leans_on(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 2287: pasted text becomes the new bot's form filled in, saying where it came from and that nothing runs
    before Create, its actions those its words lean on (Dot's Chrome for Slack, the web, files, notes, drafts) and not
    the shell; no bot is made until Create, and Create makes it with those actions and no more. Text that holds a key is
    refused in the dialog, and nothing is made. The dialog and the form fit a phone."""
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, ()) as (runtime, address), async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                page: Page = await _open(browser, address, "/agents", 1280, "light")
                dialog: Locator = await _open_import(page)
                await dialog.get_by_label("Profile or instructions").fill(
                    "Call the service with api_key: sk-live-0123456789abcdefghijABCD."
                )
                await dialog.get_by_role("button", name="Read it").click()
                await expect(dialog.get_by_role("alert")).to_contain_text("password, a key or a token")
                await dialog.get_by_label("Profile or instructions").fill(SHARED_PROFILE)
                await page.screenshot(path=tmp_path / "import-dialog-1280-light.png")
                await dialog.get_by_role("button", name="Read it").click()
                await expect(dialog).to_be_hidden()

                editor: Locator = page.locator(".agent-editor")
                await expect(editor.get_by_label("Name")).to_have_value("Brand Pulse")
                await expect(editor.get_by_label("Role")).to_have_value(
                    "Reads public mentions of the brand on the web and drafts a short digest"
                )
                # The form says it is a draft read from the pasted text, and names the Slack the profile leans on.
                note: Locator = editor.locator(".agent-draft-note")
                await expect(note).to_contain_text(re.compile("draft", re.IGNORECASE))
                await expect(note).to_contain_text("Slack")
                await expect(editor.get_by_label("Never does")).to_have_value("Reply to anyone")
                await expect(editor.locator(".tool-pick input[value='browser_open']")).to_be_checked()
                await expect(editor.locator(".tool-pick input[value='web_search']")).to_be_checked()
                await expect(editor.locator(".tool-pick input[value='shell']")).not_to_be_checked()
                await expect(editor.locator(".tool-pick-all input")).not_to_be_checked()
                ticked: list[str] = await editor.locator(".tool-picks input:checked").evaluate_all(
                    "boxes => boxes.map((box) => box.value)"
                )
                assert await runtime.store.list_agents() == [], "nothing is made before Create"
                await page.screenshot(path=tmp_path / "import-form-1280-light.png", full_page=True)

                phone: Page = await _open(browser, address, "/agents", 390, "dark")
                phone_dialog: Locator = await _open_import(phone)
                await phone_dialog.get_by_label("Profile or instructions").fill(SHARED_PROFILE)
                await phone_dialog.get_by_role("button", name="Read it").click()
                await expect(phone.locator(".agent-editor .agent-draft-note")).to_be_visible()
                assert await _overflow(phone) <= 0
                await phone.screenshot(path=tmp_path / "import-form-390-dark.png", full_page=True)
                await phone.close()

                await editor.get_by_role("button", name="Create bot").click()
                deadline: float = time.monotonic() + WAIT_S
                while not await runtime.store.list_agents():
                    assert time.monotonic() < deadline, "the bot was never made"
                    await asyncio.sleep(0.1)
                made: AgentRecord = (await runtime.store.list_agents())[0]
                assert made.name == "Brand Pulse"
                assert sorted(made.tools) == sorted(ticked), "the bot has the actions ticked, not every action"
                assert "shell" not in made.tools
                assert made.source == "import:text", "a bot of pasted text keeps that it was (item 2619)"
                await page.close()
            finally:
                await browser.close()


@pytest.mark.browser
async def test_each_template_becomes_an_agent_in_one_click_and_its_file_makes_the_same_agent_in_another_home(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    exported: Path = tmp_path / "exported.dot-agent.json"
    with scratch_home() as home, eval_environment(home, {}):
        await asyncio.to_thread(_hold_secret)
        async with _daemon(login_env, ()) as (runtime, address), async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                page: Page = await _open(browser, address, "/agents", 1280, "light")
                cards: Locator = page.locator(".template-card")
                await expect(cards).to_have_count(len(TEMPLATES))
                await _singles(page)
                await expect(cards.locator(".template-name")).to_have_text([template.name for template in TEMPLATES])
                await expect(cards.locator(".template-role")).to_have_text([template.role for template in TEMPLATES])
                await expect(cards.locator(".avatar")).to_have_count(len(TEMPLATES))
                # Every card names the tools its role leans on (item 425): the count on the card, the names a click
                # below it; the agent a click makes has every tool (item 2242).
                await expect(cards.locator(".template-tools > summary")).to_have_text(
                    [_counted(len(template.tools)) for template in TEMPLATES]
                )
                # And what its agent never does (item 875), a click below it: the edges of its job.
                assert all(template.refuses for template in TEMPLATES), "a template says what its agent never does"
                await expect(cards.locator(".template-refuses > summary")).to_have_text(
                    [_counted(len(template.refuses)) for template in TEMPLATES]
                )
                first: Locator = cards.first
                await first.locator(".template-refuses > summary").click()
                await expect(first.locator(".template-refuse-list li")).to_have_text(list(TEMPLATES[0].refuses))
                await first.locator(".template-tools > summary").click()
                # A tool the maturity scorecard lists as unproven carries the Experimental badge after its name.
                await expect(first.locator(".template-tool-chips code")).to_have_text(
                    [re.compile(rf"^{re.escape(name)}(?: Experimental)?$") for name in TEMPLATES[0].tools]
                )
                # Every tool the templates name is a tool this home has.
                await expect(cards.locator(".template-tool-chips .chip.missing")).to_have_count(0)
                await page.screenshot(path=tmp_path / "templates-1280-light.png", full_page=True)
                phone: Page = await _open(browser, address, "/agents", 390, "dark")
                await expect(phone.locator(".template-card")).to_have_count(len(TEMPLATES))
                await _singles(phone)
                # One card a row on a phone, inside the window.
                lefts: set[float] = set()
                for index in range(len(TEMPLATES)):
                    box = await phone.locator(".template-card").nth(index).bounding_box()
                    assert box is not None
                    lefts.add(box["x"])
                    await _inside_the_window(phone, phone.locator(".template-card").nth(index))
                assert len(lefts) == 1
                assert await _overflow(phone) <= 0
                await phone.screenshot(path=tmp_path / "templates-390-dark.png", full_page=True)
                await phone.close()

                # Each template becomes an agent with one click, which opens the agent's page.
                made: dict[str, str] = {}
                for template in TEMPLATES:
                    await page.goto(f"{address}/#/agents")
                    await page.get_by_role("button", name=f"Use the template {template.name}").click()
                    await _skip_setup(page, template)
                    await expect(page).to_have_url(_AGENT_URL)
                    await expect(page.locator(".agent-who .home-name")).to_have_text(template.name)
                    made[template.id] = page.url.rpartition("/")[2]
                agents: list[AgentRecord] = list(await runtime.store.list_agents())
                assert len(agents) == len(TEMPLATES)
                for template in TEMPLATES:
                    record: AgentRecord = await runtime.store.get_agent(made[template.id])
                    assert _profile(record) == {
                        "name": template.name,
                        "role": template.role,
                        "instructions": template.instructions,
                        "effort": None,
                        "approvals": None,
                        # Every tool, whatever the template names (item 2242): the owner narrows them on its page.
                        "tools": [],
                        "look": template.look.model_dump(mode="json"),
                        "refuses": "\n".join(template.refuses),
                    }
                # Every template names the tools its role leans on (item 425), and drafts what it writes to a person
                # (item 314); one that works on the web and in files alone names no tool that drives Mail, Messages or
                # a terminal.
                assert all(template.tools for template in TEMPLATES), "a template names its tools"
                assert all("draft_message" in template.instructions for template in TEMPLATES)
                assert all("draft_message" in template.tools for template in TEMPLATES)
                assert [template.id for template in TEMPLATES if DRIVERS & set(template.tools)] == [
                    "expense-manager",
                    "bug-reproduction",
                    "account-health",
                    "chief-of-staff",
                    "reviewer",
                ]
                outbound: AgentRecord = await runtime.store.get_agent(made["sales-outbound"])

                # The owner sets its bounds, then saves it as a file from its page.
                async with httpx.AsyncClient(
                    base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=WAIT_S
                ) as client:
                    changed: httpx.Response = await client.put(
                        f"/api/agents/{outbound.id}",
                        json={**_profile(outbound), "effort": "high", "approvals": "ask"},
                    )
                    assert changed.status_code == 200, changed.text
                    # Every template's agent goes out as a file.
                    for template in TEMPLATES:
                        went: httpx.Response = await client.get(f"/api/agents/{made[template.id]}/export")
                        assert went.status_code == 200, (template.id, went.text)
                    # One whose instructions hold a secret does not, and the refusal does not repeat it.
                    secret_agents: dict[str, str] = {}
                    for name, secret in (("Keyed", FORMED_KEY), ("Held", HELD_SECRET)):
                        made_one: httpx.Response = await client.post(
                            "/api/agents",
                            json={
                                "name": name,
                                "role": "",
                                "instructions": f"Use the key {secret} for the CRM.",
                                "effort": None,
                                "approvals": None,
                            },
                        )
                        assert made_one.status_code == 201, made_one.text
                        secret_agents[name] = made_one.json()["id"]
                        refused: httpx.Response = await client.get(f"/api/agents/{secret_agents[name]}/export")
                        assert refused.status_code == 422, name
                        assert "looks like a secret" in refused.text and secret not in refused.text, name
                    assert (await client.get("/api/agents/dot/export")).status_code == 422
                outbound = await runtime.store.get_agent(outbound.id)
                await page.goto(f"{address}/#/agents/{outbound.id}")
                await expect(page.locator(".agent-who .home-name")).to_have_text("Sales Outbound")
                async with page.expect_download() as downloading:
                    await _more(page)
                    await page.get_by_title(EXPORT_TITLE).click()
                download: Download = await downloading.value
                assert download.suggested_filename == "sales-outbound.dot-agent.json"
                await download.save_as(exported)
                await expect(_toast(page, "ok", "sales-outbound.dot-agent.json")).to_be_visible()
                text: str = await asyncio.to_thread(exported.read_text, encoding="utf-8")
                file: JsonObject = json.loads(text)
                # The file holds the agent's profile and nothing of this home: no id, chats, memory, or secret.
                assert set(file) == {"format", "version", *PROFILE}
                assert (file["format"], file["version"]) == ("dot-agent", 1)
                assert {field: file[field] for field in PROFILE} == _profile(outbound)
                assert outbound.id not in text and TOKEN not in text and HELD_SECRET not in text

                # An agent whose words hold what looks like a secret is not saved as a file: the page says why.
                downloads: list[Download] = []

                def kept(download: Download) -> None:
                    downloads.append(download)

                page.on("download", kept)
                await page.goto(f"{address}/#/agents/{secret_agents['Keyed']}")
                await expect(page.locator(".agent-who .home-name")).to_have_text("Keyed")
                await _more(page)
                await page.get_by_title(EXPORT_TITLE).click()
                await expect(_toast(page, "error", "looks like a secret; take it out")).to_be_visible()
                await page.wait_for_timeout(500)
                assert downloads == []
                await page.screenshot(path=tmp_path / "export-refused-1280-light.png")
            finally:
                await browser.close()
    profile: JsonObject = {field: file[field] for field in PROFILE}

    # A copy that names a tool no home has, and a file that is not an agent's.
    stranger: Path = tmp_path / "stranger.dot-agent.json"
    tools: list[str] = [*outbound.tools, STRANGE_TOOL]
    await asyncio.to_thread(stranger.write_text, json.dumps({**file, "tools": tools}), encoding="utf-8")
    broken: Path = tmp_path / "broken.json"
    await asyncio.to_thread(broken.write_text, "not an agent", encoding="utf-8")

    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, (), desktop=False) as (runtime, address), async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                phone = await _open(browser, address, "/agents", 390, "dark")
                await expect(phone.locator(".template-card")).to_have_count(len(TEMPLATES))
                await _singles(phone)
                # A tool this home does not have is marked on the card, as one the role lacks here (item 425): the
                # Mac's own tools are off, so the AppleScript three templates name is struck through.
                chief: Locator = phone.locator('.template-card[data-template="chief-of-staff"]')
                await chief.locator(".template-tools > summary").click()
                await expect(chief.locator(".template-tool-chips .chip.missing")).to_have_text(["apple_script"])
                await expect(phone.locator(".template-card").first.locator(".chip.missing")).to_have_count(0)
                await _import_opens_a_chooser(phone)
                await _import(phone, broken)
                await expect(_toast(phone, "error", "broken.json")).to_be_visible()
                await _import(phone, stranger)
                # The refusal says which action this home lacks.
                await expect(_toast(phone, "error", STRANGE_TOOL)).to_be_visible()
                assert list(await runtime.store.list_agents()) == []
                # The file from the other home makes the same agent here, and opens its page.
                await _import(phone, exported)
                await expect(phone).to_have_url(_AGENT_URL)
                await expect(phone.locator(".agent-who .home-name")).to_have_text("Sales Outbound")
                await expect(_toast(phone, "ok", "Sales Outbound")).to_be_visible()
                (imported,) = await runtime.store.list_agents()
                assert _profile(imported) == profile
                assert imported.id == phone.url.rpartition("/")[2]
                assert imported.made_by is None
                # The bar of the agent's page keeps its "…" (Edit, Export, Pause and Delete, item 993) inside a phone's
                # width.
                tools_bar: Locator = phone.locator(".stage-tools")
                await expect(tools_bar.get_by_role("button", name=re.compile(r"^More for "))).to_be_visible()
                await _inside_the_window(phone, tools_bar)
                assert await _overflow(phone) <= 0
                await phone.screenshot(path=tmp_path / "imported-390-dark.png")
            finally:
                await browser.close()


@pytest.mark.browser
async def test_a_template_schedule_is_added_switched_off_and_read_and_switched_on_on_the_agents_page(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 464: a template that suggests a schedule offers to add it with the agent, and one that suggests none does
    not; ticked, the agent is made and its schedule added switched off, as the agent's, with the template's time and
    goal (read from the daemon's schedules: the agent's page lists none since item 2856). Wide and light, and on a
    phone and dark."""
    template = next(one for one in TEMPLATES if one.id == "chief-of-staff")
    plain = next(one for one in TEMPLATES if one.cron == "")
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _daemon(login_env, ()) as (runtime, address),
            httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as http,
            async_playwright() as playwright,
        ):
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width, scheme in ((1280, "light"), (390, "dark")):
                    page: Page = await _open(browser, address, "/agents", width, scheme)
                    await _singles(page)
                    card: Locator = page.locator(f".template-card[data-template='{template.id}']")
                    await expect(card).to_be_visible()
                    no_offer: Locator = page.locator(f".template-card[data-template='{plain.id}'] .template-also")
                    await expect(no_offer).to_have_count(0)
                    also: Locator = card.get_by_role("switch", name="Also add this routine")
                    await also.click()
                    await expect(also).to_have_attribute("aria-checked", "true")
                    await card.screenshot(path=tmp_path / f"template-card-{width}-{scheme}.png")
                    await card.get_by_role("button", name=f"Use the template {template.name}").click()
                    await _skip_setup(page, template)
                    await expect(page).to_have_url(_AGENT_URL)
                    agent_id: str = page.url.rpartition("/")[2]
                    # The agent's page has no Routines section (the owner's ask for an empty chat's screen, item 2856):
                    # the routine the card added is read from the daemon's schedules.
                    await expect(page.locator("[data-section='schedules']")).to_have_count(0)
                    views: list[JsonObject] = (await http.get("/api/schedules")).raise_for_status().json()
                    kept: list[tuple[object, ...]] = [
                        (record["name"], record["cron"], record["goal"], record["enabled"], record["next_run_at"])
                        for record in (view["record"] for view in views)
                        if record["options"]["agent_id"] == agent_id
                    ]
                    assert kept == [(template.name, template.cron, template.task, False, None)], kept
                    assert await _overflow(page) <= 0
                    await page.screenshot(path=tmp_path / f"agent-schedule-{width}-{scheme}.png", full_page=True)
                    # A bot's name is one of a kind (item 2717): the second pass makes it again, so it goes.
                    (await http.delete(f"/api/agents/{agent_id}")).raise_for_status()
                    await page.close()
            finally:
                await browser.close()


def _names(team: AgentTeam) -> list[str]:
    return [next(template.name for template in TEMPLATES if template.id == member) for member in team.members]


async def test_a_team_makes_the_agents_the_owner_lacks_and_keeps_those_the_owner_has(login_env: dict[str, str]) -> None:
    """Item 504: Use team makes the agents of the team's templates, each as its template's Use makes one; an agent of
    the owner's with a member's name, in another case, is kept as it is, but for message_agent, which one that names
    its tools is given (item 512); used again, the team makes none and gives nothing; a team that is not there is a
    404. Each agent made has every tool (item 2242), so no template's list can stop a team."""
    team: AgentTeam = next(each for each in TEAMS if each.id == "engineering")
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _daemon(login_env, ()) as (_runtime, address),
            httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as http,
        ):
            listed: list[JsonObject] = (await http.get("/api/agent-teams")).raise_for_status().json()
            assert [each["id"] for each in listed] == [each.id for each in TEAMS]
            mine: JsonObject = (
                (
                    await http.post(
                        "/api/agents",
                        json={
                            "name": "REVIEWER",
                            "role": "Mine",
                            "instructions": "",
                            "effort": None,
                            "approvals": None,
                        },
                    )
                )
                .raise_for_status()
                .json()
            )
            bounded: JsonObject = (
                (
                    await http.post(
                        "/api/agents",
                        json={
                            "name": "bug reproduction",
                            "role": "Mine too",
                            "instructions": "",
                            "effort": None,
                            "approvals": None,
                            "tools": ["shell"],
                        },
                    )
                )
                .raise_for_status()
                .json()
            )
            used = await http.post(f"/api/agent-teams/{team.id}/use")
            assert used.status_code == 201, used.text
            body: JsonObject = used.json()
            made: list[JsonObject] = body["made"]
            assert [record["name"] for record in made] == ["Release QA"]
            assert [record["id"] for record in body["kept"]] == [bounded["id"], mine["id"]]
            # The agent that named its tools can hand its teammates their parts now; the one with every tool had it.
            assert body["joined"] == ["bug reproduction"]
            assert [record["tools"] for record in body["kept"]] == [["shell", "message_agent"], []]
            stored: JsonObject = (await http.get(f"/api/agents/{bounded['id']}")).raise_for_status().json()
            assert (stored["record"]["role"], stored["record"]["tools"]) == ("Mine too", ["shell", "message_agent"])
            for record in made:
                template = next(each for each in TEMPLATES if each.name == record["name"])
                assert (record["role"], record["instructions"], tuple(record["tools"])) == (
                    template.role,
                    template.instructions,
                    (),
                )
                assert record["look"] == template.look.model_dump(mode="json")
            again: JsonObject = (await http.post(f"/api/agent-teams/{team.id}/use")).raise_for_status().json()
            assert (again["made"], again["joined"]) == ([], [])
            assert [record["id"] for record in again["kept"]] == [bounded["id"], mine["id"], made[0]["id"]]
            assert (await http.post("/api/agent-teams/no-such-team/use")).status_code == 404


@pytest.mark.browser
async def test_a_team_card_makes_its_agents_in_one_click_with_their_schedules_switched_off(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 504: the Agents page offers the teams above the templates, each card with its name, what it does and the
    faces and names of its agents; Use team, its schedules asked for, makes the agents and adds the schedules of those
    that suggest one, switched off, and the toast names them; used again, it says the owner has them already. Wide and
    light, and on a phone and dark, inside the window."""
    team: AgentTeam = next(each for each in TEAMS if each.id == "growth")
    names: list[str] = _names(team)
    scheduled: list[str] = [
        template.name for template in TEMPLATES if template.id in team.members and template.cron != ""
    ]
    assert scheduled, "the team should suggest a schedule"
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _daemon(login_env, ()) as (runtime, address),
            httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as http,
            async_playwright() as playwright,
        ):
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                page: Page = await _open(browser, address, "/agents", 1280, "light")
                cards: Locator = page.locator(".team-card")
                await expect(cards).to_have_count(len(TEAMS))
                await expect(cards.locator(".template-name")).to_have_text([each.name for each in TEAMS])
                await expect(cards.locator(".template-role")).to_have_text([each.purpose for each in TEAMS])
                # The templates' gallery is as it was: a card a template.
                await expect(page.locator(".template-card")).to_have_count(len(TEMPLATES))
                card: Locator = page.locator(f".team-card[data-team='{team.id}']")
                await expect(card.locator(".team-members > li")).to_have_text(names)
                await expect(card.locator(".avatar")).to_have_count(len(names))
                also: Locator = card.get_by_role("switch", name="Also add their routines")
                await also.click()
                await expect(also).to_have_attribute("aria-checked", "true")
                await card.screenshot(path=tmp_path / "team-card-1280-light.png")
                use: Locator = card.get_by_role("button", name=f"Use the team {team.name}")
                await use.click()
                await expect(_toast(page, "ok", team.name)).to_be_visible()
                await expect(_toast(page, "ok", re.compile("routine", re.IGNORECASE))).to_be_visible()
                summaries: list[JsonObject] = (await http.get("/api/agents")).raise_for_status().json()
                assert [each["record"]["name"] for each in summaries[1:]] == names
                views: list[JsonObject] = (await http.get("/api/schedules")).raise_for_status().json()
                assert sorted((view["record"]["name"], view["record"]["enabled"]) for view in views) == sorted(
                    (name, False) for name in scheduled
                )
                await use.click()
                await expect(_toast(page, "ok", re.compile("already", re.IGNORECASE))).to_be_visible()
                assert len((await http.get("/api/agents")).raise_for_status().json()) == 1 + len(names)
                await page.screenshot(path=tmp_path / "teams-1280-light.png", full_page=True)
                await page.close()
                phone: Page = await _open(browser, address, "/agents", 390, "dark")
                await expect(phone.locator(".team-card")).to_have_count(len(TEAMS))
                for index in range(len(TEAMS)):
                    await _inside_the_window(phone, phone.locator(".team-card").nth(index))
                assert await _overflow(phone) <= 0
                await phone.screenshot(path=tmp_path / "teams-390-dark.png", full_page=True)
                await phone.close()
            finally:
                await browser.close()


@pytest.mark.browser
async def test_a_team_used_again_gives_the_agents_the_owner_had_their_schedules_once(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 722: Use team added the schedules of the agents it made alone. The owner's growth team, made before, got
    none with the switch on, and the switch was off again when the cards were drawn anew. Used again with it on, the
    agents the owner has get theirs, switched off; once more, none twice; and an agent page that lacks its template's
    schedule offers it."""
    team: AgentTeam = next(each for each in TEAMS if each.id == "growth")
    names: list[str] = _names(team)
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _daemon(login_env, ()) as (runtime, address),
            httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as http,
            async_playwright() as playwright,
        ):
            # The team, made before without its schedules.
            (await http.post(f"/api/agent-teams/{team.id}/use")).raise_for_status()
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                page: Page = await _open(browser, address, "/agents", 390, "light")
                card: Locator = page.locator(f".team-card[data-team='{team.id}']")
                for _ in range(2):
                    also: Locator = card.get_by_role("switch", name="Also add their routines")
                    await also.click()
                    await expect(also).to_have_attribute("aria-checked", "true")
                    await card.get_by_role("button", name=f"Use the team {team.name}").click()
                    await expect(page.locator(".toast").last).to_contain_text(re.compile("already", re.IGNORECASE))
                    # Use draws the cards anew as it finishes (their marks say what the owner has now), each with its
                    # switch off, and its toast stands before that read is done. Waited for: the next Use's switch is
                    # then the one the page holds, not the one this drawing takes away (run 47463261114: the click went
                    # to the card drawn before, and the assertion read the new switch's off).
                    await expect(also).to_have_attribute("aria-checked", "false")
                views: list[JsonObject] = (await http.get("/api/schedules")).raise_for_status().json()
                records: list[JsonObject] = [view["record"] for view in views]
                assert sorted(str(record["name"]) for record in records) == sorted(names), records
                assert {record["enabled"] for record in records} == {False}
                # The second Use added none twice, and said that they had them.
                await expect(page.locator(".toast").last).to_contain_text(re.compile("routine.*already", re.IGNORECASE))
                # An agent whose schedule was deleted is offered it on its page.
                first: JsonObject = next(record for record in records if record["name"] == names[0])
                (await http.delete(f"/api/schedules/{first['id']}")).raise_for_status()
                agent_id: object = first["options"]["agent_id"]
                await page.goto(f"{address}/#/agents/{agent_id}")
                # The page has no Routines section (the owner's ask for an empty chat's screen): its "…" offers it.
                await expect(page.locator("[data-section='schedules']")).to_have_count(0)
                await page.get_by_role("button", name=f"More for {names[0]}").click()
                await page.get_by_role("menuitem", name="Add its suggested routine").click()
                await expect(page.locator(".toast").last).to_contain_text(re.compile("routine.*added", re.IGNORECASE))
                # The schedule is back, with the others.
                again: list[JsonObject] = (await http.get("/api/schedules")).raise_for_status().json()
                assert len(again) == len(records)
                await page.get_by_role("button", name=f"More for {names[0]}").click()
                await expect(page.get_by_role("menuitem", name="Add its suggested routine")).to_have_count(0)
                await page.keyboard.press("Escape")
                assert await _overflow(page) <= 0
                await page.screenshot(path=tmp_path / "agent-suggested-390.png", full_page=True)
            finally:
                await browser.close()
