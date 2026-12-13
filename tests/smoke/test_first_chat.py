"""Dot's names (item 420), the first steps (item 811) and the chat that is gone (item 810), against a daemon in a
throw-away home whose default model is a stand-in that only finishes: the names are kept in the config file and said to
the model; Settings lists the first steps, which the home does not (item 2733); a chat that is gone opens New chat. No
model is called."""

import asyncio
import re
import time
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from playwright.async_api import Browser, BrowserContext, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.paths import config_path
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server import routes_assistant
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "first-chat-token"
_MODEL: str = "anthropic:claude-opus-5-5"
# How the instructions of a run's step begin; a title or a review is asked otherwise.
_RUN_PROMPT: str = "You are Dot, an autonomous agent"
_RUN_TIMEOUT_S: float = 60.0
_OWNERS_PHONE: str = "iPhone 17 Pro Max"
# What the toast of a chat that is gone says, in key words: the chat that was open last (a page opened at it, item 810)
# and any other (a link to a chat that is not here); the two must not be taken for one another.
_OPEN_LAST: re.Pattern[str] = re.compile(r"open last", re.IGNORECASE)
_NO_LONGER: re.Pattern[str] = re.compile(r"no longer", re.IGNORECASE)


class _Finisher:
    """Anthropic's provider as far as a run needs it: each run's step finishes at once, and its instructions are kept
    in ``prompts``; a title or a review gets a word."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    @property
    def name(self) -> str:
        return "anthropic"

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if _RUN_PROMPT not in request.messages[0].content:
            return await ScriptedProvider(self.name, [ScriptedTurn(text="Hello", calls=())]).complete(request, sink)
        self.prompts.append(request.messages[0].content)
        finish: ScriptedTurn = ScriptedTurn(
            text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)
        )
        return await ScriptedProvider(self.name, [finish]).complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return ModelInfo(
            id=model,
            vision=True,
            tools=True,
            thinking=True,
            efforts=("low", "medium", "high"),
            free=False,
        )

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return (await self.model_info("claude-opus-5-5"),)

    async def aclose(self) -> None:
        return None


def _home_with(tmp: Path, browser: str, assistant: str) -> Path:
    """A home whose config file runs the stand-in model, with a browser without a window and ``browser`` as the rest
    of its ``[browser]`` lines, and ``assistant`` as its ``[assistant]`` lines."""
    home: Path = tmp / "home"
    home.mkdir()
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n{browser}\n[models]\nmain = "{_MODEL}"\n\n[assistant]\n{assistant}',
        encoding="utf-8",
    )
    return home


@asynccontextmanager
async def _daemon(tmp: Path, browser: str, assistant: str) -> AsyncIterator[tuple[Runtime, RunManager, _Finisher, str]]:
    """A daemon in a throw-away home with ``browser`` and ``assistant`` as lines of its config file
    (:func:`_home_with`): its runtime, its run manager, the stand-in model and the address it serves on."""
    home: Path = await asyncio.to_thread(_home_with, tmp, browser, assistant)
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_LOG_DIR", str(tmp / "logs"))
    patch.setenv("DOT_CHROME_DIR", str(tmp / "chrome"))
    finisher: _Finisher = _Finisher()
    try:
        runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
        await runtime.router.register("anthropic", finisher)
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
                yield runtime, manager, finisher, f"http://127.0.0.1:{port}"
            finally:
                server.should_exit = True
                stopping.set()
                await serving
        finally:
            await manager.shutdown()
            await close_runtime(runtime)
    finally:
        patch.undo()


def _client(address: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30)


def _written() -> str:
    return config_path().read_text(encoding="utf-8")


async def test_the_names_are_kept_in_the_config_file_and_said_to_the_model(tmp_path: Path) -> None:
    async with (
        _daemon(tmp_path, "", 'name = "Dot"\nowner = ""\n') as (
            runtime,
            manager,
            finisher,
            address,
        ),
        _client(address) as client,
    ):
        first: dict[str, object] = (await client.get("/assistant")).json()
        assert first == {"name": "Dot", "owner": "", "mac_name": first["mac_name"], "developer_mode": False}
        named: httpx.Response = await client.put("/assistant", json={"name": "  Miro ", "owner": "Ada"})
        assert named.status_code == 200, named.text
        assert named.json()["name"] == "Miro" and named.json()["owner"] == "Ada"
        for wrong in ({"name": "   "}, {"name": "Mi\nro"}, {"owner": "x" * 41}):
            assert (await client.put("/assistant", json=wrong)).status_code == 422, wrong
        quoted: httpx.Response = await client.put("/assistant", json={"owner": 'Ada "Al" \\o/'})
        assert quoted.status_code == 200 and quoted.json()["owner"] == 'Ada "Al" \\o/', quoted.text
        assert (await client.put("/assistant", json={"owner": "Ada"})).json()["owner"] == "Ada"
        written: str = _written()
        assert 'name = "Miro"' in written and 'owner = "Ada"' in written, written
        run: RunRecord = await manager.start(
            "Say hello.", "task", None, None, "test", None, None, "standard", None, None, False, ()
        )
        done: RunRecord = await asyncio.wait_for(manager.wait(run.id), _RUN_TIMEOUT_S)
        assert done.status == "done", done.result
    prompt: str = finisher.prompts[0]
    assert "(you said) I call you Miro: answer to that name." in prompt
    assert "(you said) My name is Ada." in prompt
    assert runtime.assistant.owner_name() == "Ada"


async def test_developer_mode_is_off_at_first_and_a_change_is_kept_in_the_config_file(tmp_path: Path) -> None:
    """Developer mode (item 3020) is one setting of the daemon that the web and the phone both read: off in a config
    that does not name it, switched by ``PUT /api/assistant`` alone, written to ``[assistant]`` and read back from it by
    the next daemon, the names untouched."""
    async with (
        _daemon(tmp_path, "", 'name = "Miro"\nowner = "Ada"\n') as (_r, _m, _f, address),
        _client(address) as client,
    ):
        assert (await client.get("/assistant")).json()["developer_mode"] is False
        on: httpx.Response = await client.put("/assistant", json={"developer_mode": True})
        assert on.status_code == 200, on.text
        assert on.json()["developer_mode"] is True and on.json()["name"] == "Miro" and on.json()["owner"] == "Ada"
        assert (await client.get("/assistant")).json()["developer_mode"] is True
        assert "developer_mode = true" in _written(), _written()
        assert load_config(config_path()).assistant.developer_mode is True
        renamed: httpx.Response = await client.put("/assistant", json={"name": "Dot"})
        assert renamed.json()["developer_mode"] is True, "a change of the name leaves developer mode as it is"
        off: httpx.Response = await client.put("/assistant", json={"developer_mode": False})
        assert off.json()["developer_mode"] is False
        assert load_config(config_path()).assistant.developer_mode is False


async def _home(browser: Browser, address: str, phone: bool, playwright_devices: dict[str, object]) -> Page:
    context: BrowserContext = await browser.new_context(
        **(
            {**playwright_devices[_OWNERS_PHONE], "reduced_motion": "reduce"}  # type: ignore[dict-item]
            if phone
            else {"viewport": {"width": 1280, "height": 900}, "reduced_motion": "reduce"}
        )
    )
    page: Page = await context.new_page()
    await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
    return page


# ----- the first steps (item 811) and the chat that is gone (item 810) -------------------------------------------


async def test_the_first_steps_say_what_is_done_and_a_dot_used_for_long_is_not_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with (
        _daemon(tmp_path, "", 'name = "Dot"\nowner = "Ada"\n') as (_runtime, manager, _f, address),
        _client(address) as client,
    ):
        steps: dict[str, object] = (await client.get("/assistant/first-steps")).json()
        assert steps["fresh"] is True
        assert [(step["id"], step["done"]) for step in steps["steps"]] == [  # type: ignore[index, union-attr]
            ("name", True),
            ("passwords", False),
            ("imessage", False),
            ("phone", False),
            ("apps", False),
            ("chat", False),
        ]
        run: RunRecord = await manager.start(
            "Say hello.", "task", None, None, "ui", None, None, "standard", None, None, False, ()
        )
        await asyncio.wait_for(manager.wait(run.id), _RUN_TIMEOUT_S)
        after: dict[str, object] = (await client.get("/assistant/first-steps")).json()
        assert {step["id"]: step["done"] for step in after["steps"]}["chat"] is True  # type: ignore[index, union-attr]
        assert after["fresh"] is True
        # A first run older than the days a Dot is fresh: Settings shows no steps.
        monkeypatch.setattr(routes_assistant, "FRESH_DAYS", -1)
        assert (await client.get("/assistant/first-steps")).json()["fresh"] is False


def _fits(page: Page) -> Awaitable[bool]:
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.browser
async def test_a_fresh_settings_lists_the_first_steps_and_hide_puts_them_away_and_the_home_has_none(
    tmp_path: Path,
) -> None:
    async with (
        _daemon(tmp_path, "", 'name = "Dot"\nowner = "Ada"\n') as (_runtime, _manager, _f, address),
        _client(address) as client,
        async_playwright() as playwright,
    ):
        chromium: Browser = await playwright.chromium.launch(headless=True)
        webkit: Browser = await playwright.webkit.launch(headless=True)
        try:
            listed: list[dict[str, object]] = (await client.get("/assistant/first-steps")).json()["steps"]
            page: Page = await _home(chromium, address, False, playwright.devices)
            # The home is the composer alone (item 2733): the card of first steps stands on Settings.
            await expect(page.get_by_role("textbox", name="Goal")).to_be_visible()
            await expect(page.locator("[data-step]")).to_have_count(0)
            await page.goto(f"{address}/#/settings")
            # The card is the region that holds the steps: each step the daemon lists has its row, in whatever words.
            card = page.get_by_role("region").filter(has=page.locator("[data-step]"))
            await expect(card).to_be_visible()
            await expect(card.locator("[data-step]")).to_have_count(len(listed))
            # The card says how many steps are done of how many there are.
            await expect(card).to_contain_text(re.compile(rf"(?<!\d)1(?!\d)\D+{len(listed)}(?!\d)"))
            await expect(card.locator("[data-step='name']")).to_have_attribute("data-done", "true")
            await expect(card.locator("[data-step='passwords']")).to_have_attribute("data-done", "false")
            await expect(card.locator("a[href='#/settings/vault']")).to_have_count(1)
            await expect(card.locator("a[href='#/settings/phone']")).to_have_count(1)
            # The step done and the first chat lead nowhere: the one is done, the other is a message to Dot.
            await expect(card.locator("[data-step='name'] a")).to_have_count(0)
            await expect(card.locator("[data-step='chat'] a")).to_have_count(0)
            assert await _fits(page)
            phone: Page = await _home(webkit, address, True, playwright.devices)
            await phone.goto(f"{address}/#/settings")
            phone_card = phone.get_by_role("region").filter(has=phone.locator("[data-step]"))
            await expect(phone_card).to_be_visible()
            await phone_card.scroll_into_view_if_needed()
            assert await _fits(phone)
            # Hide is the card's one button: it puts the steps away for good.
            await card.get_by_role("button").click()
            await expect(page.locator("[data-step]")).to_have_count(0)
            await page.reload()
            # In a wider window Settings opens on General, where the card stood.
            await expect(page.locator("[data-page='general']")).to_be_visible()
            await expect(page.locator("[data-step]")).to_have_count(0)
        finally:
            await chromium.close()
            await webkit.close()


@pytest.mark.browser
async def test_a_chat_dot_opens_at_that_is_gone_opens_new_chat_and_so_does_any_other_missing_chat(
    tmp_path: Path,
) -> None:
    async with (
        _daemon(tmp_path, "", 'name = "Dot"\nowner = "Ada"\n') as (_runtime, _manager, _f, address),
        async_playwright() as playwright,
    ):
        chromium: Browser = await playwright.chromium.launch(headless=True)
        try:
            page: Page = await _home(chromium, address, False, playwright.devices)
            await expect(page.get_by_role("textbox", name="Goal")).to_be_visible()
            # The chat that was open last, which Dot opens at, is gone (a store started afresh).
            await page.evaluate("localStorage.setItem('dot.lastChat', '/runs/run_mvgone00_000000')")
            # Opened at no page, as a bookmark opens it: a load of its own, with the token kept before.
            await page.goto(f"{address}/")
            await expect(page.get_by_role("textbox", name="Goal")).to_be_visible()
            await expect(page.locator(".toast")).to_contain_text(_OPEN_LAST)
            assert page.url.endswith("#/runs"), page.url
            assert await page.evaluate("localStorage.getItem('dot.lastChat')") in (None, "/runs")
            # Opened at the token alone, as Dot.app and `dotx open` open it (item 2183: Dot.app stood at "not found").
            await page.evaluate("localStorage.setItem('dot.lastChat', '/runs/run_mvgone22_222222')")
            # A load of its own: from the same page an address that differs in the fragment alone only moves the hash.
            await page.goto("about:blank")
            await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
            await expect(page.get_by_role("textbox", name="Goal")).to_be_visible()
            await expect(page.locator(".toast").last).to_contain_text(_OPEN_LAST)
            await page.wait_for_url("**/#/runs")
            # Any other chat that is not here opens New chat too, and says so.
            await page.goto(f"{address}/#/runs/run_mvgone11_111111")
            await page.wait_for_url("**/#/runs")
            await expect(page.get_by_role("textbox", name="Goal")).to_be_visible()
            await expect(page.locator(".toast").last).to_contain_text(_NO_LONGER)
            await expect(page.get_by_text(re.compile("not found", re.IGNORECASE))).to_have_count(0)
        finally:
            await chromium.close()


@pytest.mark.browser
async def test_a_chat_dot_opened_at_and_deleted_since_opens_new_chat_saying_that_chat_is_gone(tmp_path: Path) -> None:
    """The review of item 810: the mark of the chat a page opened at stayed once that chat loaded, and a later "not
    found" of it said the chat open last was gone, as if it had been gone at the opening."""
    async with (
        _daemon(tmp_path, "", 'name = "Dot"\nowner = "Ada"\n') as (runtime, manager, _f, address),
        async_playwright() as playwright,
    ):
        run: RunRecord = await manager.start(
            "Say hello.", "task", None, None, "ui", None, None, "standard", None, None, False, ()
        )
        await asyncio.wait_for(manager.wait(run.id), _RUN_TIMEOUT_S)
        chromium: Browser = await playwright.chromium.launch(headless=True)
        try:
            page: Page = await _home(chromium, address, False, playwright.devices)
            await expect(page.get_by_role("textbox", name="Goal")).to_be_visible()
            await page.evaluate(f"localStorage.setItem('dot.lastChat', '/runs/{run.id}')")
            await page.goto(f"{address}/")
            await page.wait_for_url(f"**/#/runs/{run.id}")
            await expect(page.get_by_text("Done.").first).to_be_visible()
            await runtime.store.delete_threads([run.thread_id])
            await page.goto(f"{address}/#/runs")
            await expect(page.get_by_role("textbox", name="Goal")).to_be_visible()
            await page.goto(f"{address}/#/runs/{run.id}")
            await page.wait_for_url("**/#/runs")
            await expect(page.get_by_role("textbox", name="Goal")).to_be_visible()
            await expect(page.locator(".toast").last).to_contain_text(_NO_LONGER)
            await expect(page.locator(".toast")).not_to_contain_text(_OPEN_LAST)
        finally:
            await chromium.close()
