"""A rewind whose response is lost still gives the message back (item 3073). The daemon rewinds the chat before it
answers, and the message goes back to the owner in the answer only: a response lost after that left a chat without the
message and a box without a draft. A real daemon and a real Chrome; the scripted model plays the runs, and nothing
reaches the network.

- **Edit from here** and **Retry**, the response of the rewind lost: the page asks the daemon what it answered, and goes
  on as if it had come (the message in the box, or sent again once).
- The page cannot ask either (the link is gone with the response): the message is not lost with the page: a page opened
  after it puts the message in the box of the chat, and nothing is sent that the owner did not send.
"""

import asyncio
import json
import re

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Locator, Page, Route, async_playwright, expect
from test_chat_calm import TOKEN, _daemon, _done

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_environment, scratch_home
from dotagent.evals.types import ScriptedTurn
from dotagent.runtime import Runtime
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_FIRST: str = "Name three rivers of Turkey"
_SECOND: str = "Which one is the longest?"
_NOTES: str = "localStorage.getItem('dot.rewinds')"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _said(text: str) -> ScriptedTurn:
    return ScriptedTurn(text=text, calls=())


async def _chat(manager: RunManager, goal: str, thread: str | None) -> RunRecord:
    return await manager.start(
        goal, "chat", SCRIPTED_MODEL, thread, "test", None, None, "standard", None, "yolo", False, ()
    )


async def _page(browser: Browser, address: str) -> tuple[BrowserContext, Page]:
    context: BrowserContext = await browser.new_context(
        viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
    )
    page: Page = await context.new_page()
    await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
    return context, page


async def _lose_the_response(page: Page, asked: list[str], *, receipt_too: bool) -> None:
    """The daemon gets each rewind and makes it; the answer never reaches the page. With ``receipt_too`` the page cannot
    ask what it answered either, as when the link is gone with the response."""

    async def lose(route: Route) -> None:
        method: str = route.request.method
        if method == "POST":
            await route.fetch()
            asked.append(method)
            await route.abort("failed")
        elif receipt_too:
            asked.append(method)
            await route.abort("failed")
        else:
            await route.fallback()

    await page.route("**/api/runs/*/rewind", lose)


async def _rewind_from(page: Page, button: str, choice: str) -> None:
    """Press ``button`` under the page's last message or answer and ``choice`` in the dialog that follows."""
    if button == "Retry":
        answer: Locator = page.locator("article.answer").last
        await answer.hover()
        await answer.get_by_role("button", name="Retry").click()
    else:
        await page.locator(".run-thread > .user-message").get_by_role("button", name="Edit from here").click()
    await page.locator("dialog[open]").get_by_role("button", name=choice, exact=True).click()


async def _two_turns(manager: RunManager, runtime: Runtime) -> tuple[RunRecord, RunRecord]:
    first: RunRecord = await _done(runtime, await _chat(manager, _FIRST, None))
    second: RunRecord = await _done(runtime, await _chat(manager, _SECOND, first.thread_id))
    return first, second


async def test_edit_from_here_with_its_response_lost_gives_the_message_back_all_the_same(
    login_env: dict[str, str],
) -> None:
    turns: list[ScriptedTurn] = [_said("Kızılırmak, Fırat and Dicle."), _said("The Fırat, at first.")]
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, turns) as (runtime, manager, address), async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                first, second = await _two_turns(manager, runtime)
                context, page = await _page(browser, address)
                await page.goto(f"{address}/#/runs/{second.id}")
                await expect(page.locator("article.answer").last).to_contain_text("The Fırat, at first.")
                asked: list[str] = []
                await _lose_the_response(page, asked, receipt_too=False)

                await _rewind_from(page, "Edit from here", "Keep the file changes")

                # The chat went back once, and the page, told what the daemon answered, went on as if it had come.
                await expect(page).to_have_url(f"{address}/#/runs/{first.id}")
                await expect(page.locator(".dock textarea")).to_have_value(_SECOND)
                assert asked == ["POST"]
                assert [run.id for run in await runtime.store.list_runs(50, first.thread_id)] == [first.id]
                assert await page.evaluate(_NOTES) is None, (
                    "the note of the rewind is let go once the message is in a box"
                )
                await context.close()
            finally:
                await browser.close()


async def test_retry_with_its_response_lost_sends_the_message_again_once(login_env: dict[str, str]) -> None:
    turns: list[ScriptedTurn] = [
        _said("Kızılırmak, Fırat and Dicle."),
        _said("The Fırat, at first."),
        _said("The Kızılırmak is the longest within Turkey."),
    ]
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, turns) as (runtime, manager, address), async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                first, second = await _two_turns(manager, runtime)
                context, page = await _page(browser, address)
                await page.goto(f"{address}/#/runs/{second.id}")
                await expect(page.locator("article.answer").last).to_contain_text("The Fırat, at first.")
                asked: list[str] = []
                await _lose_the_response(page, asked, receipt_too=False)

                await _rewind_from(page, "Retry", "Retry")

                await expect(page.locator("article.answer").last).to_contain_text(
                    "The Kızılırmak is the longest within Turkey."
                )
                kept: list[RunRecord] = await runtime.store.list_runs(50, first.thread_id)
                assert [run.id for run in kept][1:] == [first.id], kept
                assert [run.goal for run in kept] == [_SECOND, _FIRST]
                assert asked == ["POST"]
                assert await page.evaluate(_NOTES) is None
                await context.close()
            finally:
                await browser.close()


@pytest.mark.parametrize("button", ["Edit from here", "Retry"])
async def test_a_rewind_whose_response_and_receipt_are_both_lost_gives_the_message_back_to_the_next_page(
    login_env: dict[str, str], button: str
) -> None:
    turns: list[ScriptedTurn] = [_said("Kızılırmak, Fırat and Dicle."), _said("The Fırat, at first.")]
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, turns) as (runtime, manager, address), async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                first, second = await _two_turns(manager, runtime)
                context, page = await _page(browser, address)
                await page.goto(f"{address}/#/runs/{second.id}")
                await expect(page.locator("article.answer").last).to_contain_text("The Fırat, at first.")
                asked: list[str] = []
                await _lose_the_response(page, asked, receipt_too=True)

                await _rewind_from(page, button, "Retry" if button == "Retry" else "Keep the file changes")

                # The chat went back, the page learned nothing, and nothing was sent: the message waits in a note.
                await expect(page.locator(".toast.error").last).to_be_visible()
                assert asked[:2] == ["POST", "GET"]
                assert [run.id for run in await runtime.store.list_runs(50, first.thread_id)] == [first.id]
                assert await page.evaluate(_NOTES) is not None

                # A page opened later asks the daemon what it answered, puts the message in the box it belongs in and
                # says so; the chat's box has it.
                await page.unroute("**/api/runs/*/rewind")
                await page.reload()
                await expect(page.locator(".toast.ok").last).to_contain_text("Your message is back in its box")
                assert await page.evaluate(_NOTES) is None
                await page.locator(".toast.ok").last.get_by_role("button", name="Open").click()
                await expect(page).to_have_url(f"{address}/#/runs/{first.id}")
                await expect(page.locator(".dock textarea")).to_have_value(_SECOND)
                assert [run.id for run in await runtime.store.list_runs(50, first.thread_id)] == [first.id]
                await context.close()
            finally:
                await browser.close()


async def test_the_daemon_keeps_what_a_rewind_answered_and_a_chat_not_rewound_has_no_answer(
    login_env: dict[str, str],
) -> None:
    turns: list[ScriptedTurn] = [_said("Kızılırmak, Fırat and Dicle."), _said("The Fırat, at first.")]
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, turns) as (runtime, manager, address):
            first, second = await _two_turns(manager, runtime)
            async with httpx.AsyncClient(
                base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30
            ) as client:
                # Nothing was rewound: nothing to answer with, and asking rewinds nothing.
                nothing: httpx.Response = await client.get(f"/runs/{second.id}/rewind")
                assert nothing.status_code == 404, nothing.text
                assert [run.id for run in await runtime.store.list_runs(50, first.thread_id)] == [second.id, first.id]
                assert (await client.get("/runs/run_missing/rewind")).status_code == 404

                made: httpx.Response = await client.post(f"/runs/{second.id}/rewind", json={"files": "keep"})
                assert made.status_code == 200, made.text
                kept: httpx.Response = await client.get(f"/runs/{second.id}/rewind")
                assert kept.status_code == 200, kept.text
                # The same answer, whenever it is asked for, and the chat is not rewound again by asking.
                assert kept.json() == made.json()
                assert (made.json()["back_to"], made.json()["text"]) == (first.id, _SECOND)
                assert (await client.get(f"/runs/{second.id}/rewind")).json() == made.json()
                again: httpx.Response = await client.post(f"/runs/{second.id}/rewind", json={"files": "keep"})
                assert again.status_code == 409, again.text
                # The first run was not rewound to before: it has no answer, and the receipt is no page's to draw.
                assert (await client.get(f"/runs/{first.id}/rewind")).status_code == 404
                events: httpx.Response = await client.get(f"/runs/{second.id}/events", params={"limit": 100})
                assert "rewind_receipt" not in {event["kind"] for event in events.json()}


async def test_the_opening_curtain_lifts_when_another_page_opens_under_it(login_env: dict[str, str]) -> None:
    """The curtain Dot opens with (item 328) belongs to the opening page (item 3452): opening on the later run
    with its read held, then going to the earlier run, leaves one dock box, not the curtain's beside the page's.
    The same chat going on at its newest run is the same page, so the curtain stays over it until it shows."""
    turns: list[ScriptedTurn] = [_said("Kızılırmak, Fırat and Dicle."), _said("The Fırat, at first.")]
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, turns) as (runtime, manager, address), async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                first, second = await _two_turns(manager, runtime)

                def look(run: RunRecord) -> str:
                    kept: str = json.dumps(
                        {
                            "runId": run.id,
                            "name": "Dot",
                            "title": "Chat",
                            "sub": "",
                            "placeholder": "Message",
                            "mascot": False,
                        }
                    )
                    return f"localStorage.setItem('dot.chatLook', {json.dumps(kept)})"

                # Another page under the curtain: it lifts at once.
                context, page = await _page(browser, address)
                release: asyncio.Event = asyncio.Event()

                async def hold_second(route: Route) -> None:
                    await release.wait()
                    await route.continue_()

                await page.evaluate(look(second))
                # The curtain's own three seconds stand still, so only opening another page can lift it here.
                await page.add_init_script(
                    "const realSetTimeout = window.setTimeout;"
                    "window.setTimeout = (cb, ms, ...args) => realSetTimeout(cb, ms === 3000 ? 30000 : ms, ...args);"
                    "document.addEventListener('dot:page-ready', (event) => event.stopPropagation(), true);"
                )
                await page.route(re.compile(rf"/api/runs/{second.id}$"), hold_second)
                await page.goto(f"{address}/?open=curtain#/runs/{second.id}")
                await expect(page.locator(".waiting .dock textarea")).to_have_count(1)
                await page.evaluate(f"location.hash = '#/runs/{first.id}'")
                await expect(page.locator("article.answer").last).to_contain_text("Kızılırmak", timeout=15000)
                await expect(page.locator(".dock textarea")).to_have_count(1, timeout=1000)
                release.set()
                await context.close()

                # The same chat going on at its newest run: the curtain stays. The page-ready frame is held, so
                # the curtain is still up when the chat goes on; the newest run's read is held too.
                context, page = await _page(browser, address)
                release = asyncio.Event()
                await page.evaluate(look(first))
                await page.add_init_script(
                    "document.addEventListener('dot:page-ready', (event) => event.stopPropagation(), true);"
                )
                await page.add_init_script(f"sessionStorage.setItem('dot.chatShown.{first.thread_id}', '{first.id}')")
                await page.route(re.compile(rf"/api/runs/{second.id}$"), hold_second)
                await page.goto(f"{address}/?open=curtain-again#/runs/{first.id}")
                await page.wait_for_function("hash => location.hash === hash", arg=f"#/runs/{second.id}", timeout=15000)
                await expect(page.locator(".waiting")).to_have_count(1)
                release.set()
                await expect(page.locator("article.answer").last).to_contain_text("The Fırat, at first.")
                await expect(page.locator(".waiting")).to_have_count(0)
                await expect(page.locator(".dock textarea")).to_have_count(1)
                await context.close()
            finally:
                await browser.close()
