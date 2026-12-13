"""What the pages tell (item 190): a chat whose queue could not be read says so, with Read again; the rules page
follows the rules changed on another page; the sign-in screen of a daemon that could not answer names its log by the
command that names its folder; a page that an update of Dot left out of date says so and is loaded again. In Chrome,
wide and on a phone, light and dark.

No network and no model service is used: the scripted model plays the runs of a daemon served by a real server.
"""

import asyncio
import json
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
import pytest
import pytest_asyncio
from dock_scenario import is_phone, open_sheet
from playwright.async_api import APIResponse, Browser, Locator, Page, Response, Route, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.core.paths import workspace_dir
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = [pytest.mark.asyncio(loop_scope="module"), pytest.mark.browser]

GOAL: str = "Wait for the build."
SUMMARY: str = "Then write the summary."
RULE: str = "No forced deletes in the projects folder"
TOKEN: str = "pages-tell-test-token"
WAIT_S: float = 30.0
# What the daemon says when it cannot read the queue: the page tells the owner this, not a sentence of its own.
BUSY: str = "the store is busy"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
# Runs until the test creates the file ``stop`` in the workspace, at most 30 seconds.
_WAIT_COMMAND: str = "for i in $(seq 300); do [ -e stop ] && break; sleep 0.1; done"
_WAITING: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="shell", arguments={"command": _WAIT_COMMAND}),)
)
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "The build is done.", "success": True}),)
)
_SHOTS: tuple[tuple[int, Literal["light", "dark"]], ...] = (
    (1280, "light"),
    (1280, "dark"),
    (390, "light"),
    (390, "dark"),
)
_SETTLE_MS: int = 300
# What the pages of an updated daemon are, as the status a page reads tells it.
_OTHER_PAGES: str = "0" * 16


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _daemon(
    login_env: dict[str, str], turns: list[ScriptedTurn]
) -> AsyncIterator[tuple[Runtime, RunManager, str]]:
    """The daemon in the home of the environment, whose model plays ``turns``, served at the address it yields."""
    runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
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
            yield runtime, manager, f"http://127.0.0.1:{port}"
        finally:
            await asyncio.to_thread(_let_the_command_end)
            server.should_exit = True
            stopping.set()
            await serving
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


@asynccontextmanager
async def _api(address: str) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=WAIT_S
    ) as client:
        yield client


@asynccontextmanager
async def _chrome(runtime: Runtime) -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            yield browser
        finally:
            await browser.close()


def _let_the_command_end() -> None:
    workspace: Path = workspace_dir()
    if workspace.is_dir():
        (workspace / "stop").touch()


async def _signed_in(browser: Browser, address: str, width: int, scheme: Literal["light", "dark"]) -> Page:
    """A page of the daemon at ``address``, signed in, at ``width`` in ``scheme``."""
    # Without the service worker: once it controls the page, the page's requests pass through it, past the routes a
    # test puts in place.
    page: Page = await browser.new_page(
        viewport={"width": width, "height": 800},
        color_scheme=scheme,
        reduced_motion="reduce",
        service_workers="block",
    )
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    await page.goto(ui_url(host, port, TOKEN))
    await expect(page.locator("main.page")).to_be_visible()
    return page


async def _shot(page: Page, path: Path) -> None:
    await page.mouse.move(0, 0)
    await page.wait_for_timeout(_SETTLE_MS)
    await page.screenshot(path=str(path))


async def _until_called(runtime: Runtime, run_id: str) -> None:
    """Wait until the run called its tool: it is at work on it then."""
    deadline: float = time.monotonic() + WAIT_S
    while not await runtime.store.events_of_kind(run_id, "tool_call", 1):
        assert time.monotonic() < deadline, f"the run {run_id} called no tool in {WAIT_S} s"
        await asyncio.sleep(0.05)


def _refusing_reads(refused: list[str]) -> Callable[[Route], Awaitable[None]]:
    """A handler that answers every read of a chat's queue as a daemon that could not read it does (503), and lets
    the rest through; each refused address goes to ``refused``."""

    async def handle(route: Route) -> None:
        if route.request.method != "GET":
            await route.continue_()
            return
        refused.append(route.request.url)
        body: str = json.dumps({"message": BUSY, "context": {}})
        await route.fulfill(status=503, content_type="application/json", body=body)

    return handle


async def _from_other_pages(route: Route) -> None:
    """The daemon's status, as an updated daemon that serves other pages tells it."""
    answer: APIResponse = await route.fetch()
    status: dict[str, object] = await answer.json()
    await route.fulfill(status=answer.status, json={**status, "pages": _OTHER_PAGES})


async def test_a_queue_that_could_not_be_read_says_so_and_is_read_again(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Before, the page showed no queue at all and said nothing; its message seemed lost."""
    with scratch_home() as home, eval_environment(home, {}):
        turns: list[ScriptedTurn] = [_WAITING, _FINISH, _FINISH]
        async with _daemon(login_env, turns) as (runtime, manager, address), _api(address) as api:
            started: httpx.Response = await api.post(
                "/api/runs",
                json={"goal": GOAL, "model": SCRIPTED_MODEL, "approvals": "yolo", "key": str(uuid.uuid4())},
            )
            run_id: str = started.json()["id"]
            thread_id: str = started.json()["thread_id"]
            await _until_called(runtime, run_id)
            queued: httpx.Response = await api.post(
                f"/api/threads/{thread_id}/queue", json={"text": SUMMARY, "model": SCRIPTED_MODEL, "approvals": "yolo"}
            )
            assert queued.status_code == 201, queued.text
            async with _chrome(runtime) as browser:
                for width, scheme in _SHOTS:
                    page: Page = await _signed_in(browser, address, width, scheme)
                    refused: list[str] = []
                    # A failed bundled read falls back to the queue's own endpoint. Neither can read the queue.
                    await page.route(f"**/api/threads/{thread_id}/view?dock=true", _refusing_reads(refused))
                    await page.route(f"**/api/threads/{thread_id}/queue", _refusing_reads(refused))
                    await page.goto(f"{address}/#/runs/{run_id}")
                    # The page says the queue could not be read, with the reason the daemon gave.
                    unread: Locator = page.locator(".queue-unread")
                    await expect(unread).to_contain_text(BUSY)
                    assert any(url.endswith("/queue") for url in refused), "the page did not read the queue"
                    # A phone shows the queue in the sheet its segment of the capsule opens, which says it is unread.
                    if is_phone(page):
                        await open_sheet(page, "queue")
                    # The note is on screen and offers one control, the one that reads again.
                    await expect(unread).to_be_visible()
                    retry: Locator = unread.get_by_role("button")
                    await expect(retry).to_have_count(1)
                    await expect(retry).to_be_enabled()
                    await _shot(page, tmp_path / f"queue-unread-{width}-{scheme}.png")
                    await page.unroute(f"**/api/threads/{thread_id}/view?dock=true")
                    await page.unroute(f"**/api/threads/{thread_id}/queue")
                    # The control reads the queue again: the note goes and the queued message shows.
                    await retry.click()
                    await expect(unread).to_be_hidden()
                    await expect(page.locator(".queue-list > li")).to_have_count(1)
                    await expect(page.locator(".queue-list")).to_contain_text(SUMMARY)
                    await page.close()
            await asyncio.to_thread(_let_the_command_end)
            async with asyncio.timeout(WAIT_S):
                assert (await manager.wait(run_id)).status == "done"


async def test_an_older_answer_of_the_queue_does_not_paint_over_a_newer_one(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 559: two changes of the queue close together (a message queued, then taken out) put two reads on their
    way, and the answer of the first, that came last, drew the queue as it was and left the message in it. The answer
    of the read sent last is the one that stays."""
    with scratch_home() as home, eval_environment(home, {}):
        turns: list[ScriptedTurn] = [_WAITING, _FINISH, _FINISH]
        async with _daemon(login_env, turns) as (runtime, manager, address), _api(address) as api:
            started: httpx.Response = await api.post(
                "/api/runs",
                json={"goal": GOAL, "model": SCRIPTED_MODEL, "approvals": "yolo", "key": str(uuid.uuid4())},
            )
            run_id: str = started.json()["id"]
            thread_id: str = started.json()["thread_id"]
            await _until_called(runtime, run_id)
            queued: httpx.Response = await api.post(
                f"/api/threads/{thread_id}/queue", json={"text": SUMMARY, "model": SCRIPTED_MODEL, "approvals": "yolo"}
            )
            assert queued.status_code == 201, queued.text
            async with _chrome(runtime) as browser:
                page: Page = await _signed_in(browser, address, 1280, "light")
                await page.goto(f"{address}/#/runs/{run_id}")
                rows: Locator = page.locator(".queue-list > li")
                await expect(rows).to_have_count(1)
                # The answer of the first read after this is held until the test lets it go, whatever it says.
                holding: asyncio.Event = asyncio.Event()
                release: asyncio.Event = asyncio.Event()
                reads: list[Route] = []
                # The answers the page gets to the reads of the queue, the first that arrives and the second.
                first: asyncio.Event = asyncio.Event()
                second: asyncio.Event = asyncio.Event()

                async def hold_the_first(route: Route) -> None:
                    if route.request.method != "GET" or reads:
                        await route.continue_()
                        return
                    reads.append(route)
                    answer: APIResponse = await route.fetch()
                    holding.set()
                    await release.wait()
                    await route.fulfill(response=answer)

                await page.route(f"**/api/threads/{thread_id}/queue", hold_the_first)

                def count_answer(response: Response) -> None:
                    if response.request.method == "GET" and response.url.endswith(f"/{thread_id}/queue"):
                        (second if first.is_set() else first).set()

                page.on("response", count_answer)
                later: httpx.Response = await api.post(
                    f"/api/threads/{thread_id}/queue",
                    json={"text": "Then tidy up.", "model": SCRIPTED_MODEL, "approvals": "yolo"},
                )
                assert later.status_code == 201, later.text
                async with asyncio.timeout(WAIT_S):
                    await holding.wait()
                # The message is taken out: the read that follows answers at once with the queue as it is.
                gone: httpx.Response = await api.delete(f"/api/queue/{later.json()['messages'][-1]['id']}")
                assert gone.status_code == 200, gone.text
                await asyncio.wait_for(first.wait(), WAIT_S)
                await expect(rows).to_have_count(1)
                # The older answer comes now, last, with the message still in it.
                release.set()
                await asyncio.wait_for(second.wait(), WAIT_S)
                await page.wait_for_timeout(_SETTLE_MS)
                await expect(rows).to_have_count(1)
                await expect(page.locator(".queue-list")).not_to_contain_text("Then tidy up.")
                await page.close()
            await asyncio.to_thread(_let_the_command_end)
            async with asyncio.timeout(WAIT_S):
                assert (await manager.wait(run_id)).status == "done"


async def test_the_rules_page_follows_the_rules_changed_on_another_page(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Before, a rule added or deleted elsewhere showed here only once the page was loaded again."""
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, []) as (runtime, _, address), _api(address) as api, _chrome(runtime) as browser:
            page: Page = await _signed_in(browser, address, 1280, "light")
            await page.goto(f"{address}/#/settings/rules")
            rows: Locator = page.locator("[data-rule]")
            # No rule is drawn yet: the page has no row, whatever its place says instead.
            await expect(page.get_by_role("heading", level=1)).to_be_visible()
            await expect(rows).to_have_count(0)
            rule: httpx.Response = await api.post(
                "/api/rules",
                json={"behavior": "ask", "tool_glob": "shell", "match_regex": "rm -rf", "description": RULE},
            )
            assert rule.status_code == 201, rule.text
            rule_id: str = rule.json()["id"]
            # The row reads as a sentence (item 622) that holds what the rule matches; the rule's why is under its
            # Details.
            row: Locator = page.locator(f"[data-rule='{rule_id}']")
            await expect(rows).to_have_count(1)
            await expect(row).to_contain_text("rm -rf")
            await expect(row.get_by_role("switch")).to_have_attribute("aria-checked", "true")
            await row.locator(f"[aria-controls='rule-facts-{rule_id}']").click()
            await expect(row.locator(f"#rule-facts-{rule_id}")).to_contain_text(RULE)
            switched: httpx.Response = await api.patch(f"/api/rules/{rule_id}", json={"enabled": False})
            assert switched.status_code == 200, switched.text
            await expect(row.get_by_role("switch")).to_have_attribute("aria-checked", "false")
            # The page draws the row again as the rules change: scroll to what is there when the script runs, not to
            # an element that may have left the page by then (item 540).
            await page.evaluate(
                f"document.querySelector(\"[data-rule='{rule_id}']\")?.scrollIntoView({{ block: 'center' }})"
            )
            await _shot(page, tmp_path / "rules-followed.png")
            deleted: httpx.Response = await api.delete(f"/api/rules/{rule_id}")
            assert deleted.status_code == 200, deleted.text
            await expect(rows).to_have_count(0)


async def test_the_sign_in_screen_of_a_daemon_that_could_not_answer_names_its_log_by_a_command(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Before, it named ``~/Library/Logs/Dot/dotx.log``, where the log of a daemon given another folder is not."""
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, []) as (runtime, _, address), _chrome(runtime) as browser:
            host, port = "127.0.0.1", int(address.rpartition(":")[2])
            failure: str = "Dot failed on an error it did not expect"
            body: str = json.dumps({"message": failure, "context": {}})
            for width, scheme in _SHOTS:
                page: Page = await browser.new_page(
                    viewport={"width": width, "height": 800}, color_scheme=scheme, reduced_motion="reduce"
                )

                async def fail(route: Route) -> None:
                    await route.fulfill(status=500, content_type="application/json", body=body)

                await page.route("**/api/status", fail)
                await page.goto(ui_url(host, port, TOKEN))
                # The screen says Dot answered with an error: a note, the error itself under its Details, and a
                # control that asks again.
                await expect(page.locator(".note.bad")).to_be_visible()
                details: Locator = page.locator("details")
                await details.locator("summary").click()
                await expect(details).to_contain_text(failure)
                await expect(details).to_contain_text("500")
                # The log is named by the command that names its folder, not by a path Dot cannot know.
                await expect(details).to_contain_text("dotx service status")
                assert "Library/Logs" not in await page.locator("body").inner_text()
                await _shot(page, tmp_path / f"sign-in-failed-{width}-{scheme}.png")
                async with page.expect_request("**/api/status", timeout=WAIT_S * 1000):
                    await page.get_by_role("button").click()
                await page.close()


async def test_a_page_that_an_update_left_out_of_date_says_so_and_is_loaded_again(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Before, the page went on with the pages it was loaded from beside an updated daemon, and said nothing."""
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, []) as (runtime, _, address), _chrome(runtime) as browser:
            for width, scheme in _SHOTS:
                page: Page = await _signed_in(browser, address, width, scheme)
                banner: Locator = page.locator(".banner.update")
                await expect(banner).to_be_hidden()
                await page.route("**/api/status", _from_other_pages)
                # The page reads the status again when its window gets the focus (as on a timer and after an event).
                await page.evaluate("window.dispatchEvent(new Event('focus'))")
                await expect(banner).to_be_visible()
                await expect(banner).to_have_text(re.compile(r"\S"))
                await _shot(page, tmp_path / f"updated-{width}-{scheme}.png")
                await page.unroute("**/api/status")
                await banner.get_by_role("button").click()
                await expect(page.locator("main.page")).to_be_visible()
                await page.evaluate("window.dispatchEvent(new Event('focus'))")
                await page.wait_for_timeout(_SETTLE_MS)
                await expect(page.locator(".banner.update")).to_be_hidden()
                await page.close()
