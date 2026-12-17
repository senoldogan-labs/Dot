"""What the owner does on the phone with no link is kept and sent once when it is back (item 1523): a message made
with no link shows at once under the chat as "Waiting to send", survives the page being killed, goes once and in order
when the link returns (the daemon's saved owner messages are counted), is not sent twice when an answer after the
daemon took it is lost (the key the daemon dedupes by), can be taken back to be edited or left to the owner after a day,
and an answer to a question that was answered meanwhile says so. A real daemon in a throw-away home; Chromium with a
phone's screen sent offline with ``context.set_offline`` (Playwright's WebKit cannot be sent offline). Item 3073: two
pages of one browser share the outbox's store, so what each keeps offline stays kept, and is sent once, whichever page
is open when the link returns; and a message that the browser could not keep is not told as kept: it stays in the box.
"""

import asyncio
from unittest.mock import Mock

import httpx
import pytest
import pytest_asyncio
from dock_scenario import QUEUED, Scene, read_login, scene
from playwright.async_api import Browser, BrowserContext, Page, Route, async_playwright, expect
from pwa_scene import keep_shell, open_chat, phone, until_kept

from dotagent.store.models import QueuedMessage

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_WORDS: str = "Then check the build log too."
# Make what waits in the outbox 25 hours old, as a phone that was left a day would hold it.
_MAKE_OLD: str = """async () => {
  const open = indexedDB.open('dot-cache');
  const db = await new Promise((resolve) => { open.onsuccess = () => resolve(open.result); });
  const tx = db.transaction('outbox', 'readwrite');
  const store = tx.objectStore('outbox');
  const read = store.getAll();
  const all = await new Promise((resolve) => { read.onsuccess = () => resolve(read.result); });
  for (const entry of all) { entry.madeAt -= 25 * 3600 * 1000; store.put(entry); }
  await new Promise((resolve) => { tx.oncomplete = () => resolve(); });
  db.close();
}"""


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login()


# A browser whose IndexedDB cannot take a write (a full disk, a private window that refuses): the store opens and reads,
# and every put fails.
_NO_WRITES: str = (
    "IDBObjectStore.prototype.put = function () { throw new DOMException('the disk is full', 'QuotaExceededError'); };"
)

# A browser whose IndexedDB never answers: a request that neither succeeds nor fails (a Home Screen app just woken).
_NO_ANSWER: str = "indexedDB.open = () => ({});"


async def _queued(working: Scene) -> list[str]:
    """The words of the messages in the chat's queue, as the daemon holds them."""
    held: list[QueuedMessage] = await working.runtime.store.list_queued(working.run.thread_id)
    return [message.text for message in held]


async def _sent(working: Scene) -> list[str]:
    """The owner messages the daemon recorded in this chat's run."""
    return await working.runtime.store.owners_steers(working.run.thread_id)


async def _until_sent(working: Scene, expected: list[str]) -> None:
    """Wait for every expected message to be recorded, then, after a settle in which a second delivery would land,
    check its exact order and count."""
    async with asyncio.timeout(20):
        while len(await _sent(working)) < len(expected):  # noqa: ASYNC110
            await asyncio.sleep(0.2)
    await asyncio.sleep(1.5)
    assert await _sent(working) == expected


async def _received(working: Scene) -> list[str]:
    """Every word the daemon holds from the owner in this chat, wherever the router put it: steered into the run,
    waiting in the queue, or the goal of a run (a message that came after the run at work ended)."""
    goals: list[str] = [run.goal for run in await working.runtime.store.list_runs(50, working.run.thread_id)]
    return [*await _sent(working), *await _queued(working), *goals]


async def _until_received_once(working: Scene, expected: list[str]) -> None:
    """Wait until the daemon holds each of ``expected``, then, after a settle in which a second delivery would land,
    check that it holds each exactly once (the run at work ends after its first steer on the scripted model, so the
    second message may meet another route than the first)."""
    async with asyncio.timeout(20):
        while not set(expected) <= set(await _received(working)):  # noqa: ASYNC110
            await asyncio.sleep(0.2)
    await asyncio.sleep(1.5)
    held: list[str] = await _received(working)
    assert [held.count(words) for words in expected] == [1] * len(expected), held


async def _settled(page: Page) -> None:
    """The page stands as it opened: the curtain is lifted and the run is shown at work, so that the link is lost under
    a page that has begun, not while it begins."""
    await expect(page.locator(".waiting")).to_have_count(0, timeout=20_000)
    await expect(page.locator(".capsule")).to_contain_text("Waiting for 2 helpers", timeout=20_000)
    await expect(page.locator(".composer textarea").first).to_be_visible()


async def _send(page: Page, words: str) -> None:
    """Type ``words`` in the chat's composer and press its send button."""
    box = page.locator(".composer textarea").first
    await box.fill(words)
    # With the box empty, the send button of a run at work is its Stop: it is the send once the words are in.
    button = page.locator(".composer .send").first
    await expect(button).not_to_contain_text("Stop")
    await button.click()


async def _phone_at_work(
    playwright: object, working: Scene, workers: str = "allow"
) -> tuple[Browser, BrowserContext, Page]:
    browser: Browser = await playwright.chromium.launch(  # type: ignore[attr-defined]
        channel=working.runtime.config.browser.channel, headless=True
    )
    context: BrowserContext = await phone(browser, playwright, workers=workers)  # type: ignore[arg-type]
    page: Page = await open_chat(context, working.address, working.token, working.run.id)
    await expect(page.locator(".capsule")).to_contain_text("Waiting for 2 helpers", timeout=20_000)
    await until_kept(page, chats=1, lists=2)
    return browser, context, page


async def test_a_message_made_with_no_link_waits_survives_the_page_and_goes_once_when_the_link_is_back(
    login_env: dict[str, str],
) -> None:
    async with scene(login_env, "work") as working, async_playwright() as playwright:
        browser, context, page = await _phone_at_work(playwright, working)
        try:
            await keep_shell(page)
            await _settled(page)
            before: list[str] = await _queued(working)
            assert before == [QUEUED]
            await context.set_offline(True)
            await _send(page, _WORDS)
            row = page.locator(".outbox-row")
            await expect(row).to_have_count(1)
            await expect(row).to_contain_text(_WORDS)
            await expect(row).to_contain_text("Waiting to send")
            await expect(row.get_by_role("button", name="Retry now")).to_be_visible()
            await expect(row.get_by_role("button", name="Edit")).to_be_visible()
            # The box is empty: the message is the outbox's now.
            await expect(page.locator(".composer textarea").first).to_have_value("")
            assert await _queued(working) == before
            assert await _sent(working) == []

            # The page is killed and opened again with no link: the message is still waiting, once.
            await page.close()
            again: Page = await context.new_page()
            await again.goto(f"{working.address}/#/runs/{working.run.id}")
            row = again.locator(".outbox-row")
            await expect(row).to_have_count(1, timeout=20_000)
            await expect(row).to_contain_text(_WORDS)
            await expect(row).to_contain_text("Waiting to send")

            # The link is back: it goes once, in order, and the row is gone.
            await context.set_offline(False)
            await expect(row).to_have_count(0, timeout=20_000)
            await _until_sent(working, [_WORDS])
            assert await _queued(working) == before
            await context.close()
        finally:
            await browser.close()


async def test_a_database_that_never_answers_does_not_hold_up_what_is_sent(login_env: dict[str, str]) -> None:
    """The page keeps what it reads and what waits in IndexedDB, and what it does is never held up by it: with a
    database that does not answer, the chat opens and a message made with the link well goes at once, with no row
    left waiting."""
    async with scene(login_env, "work") as working, async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(
            channel=working.runtime.config.browser.channel, headless=True
        )
        try:
            context: BrowserContext = await phone(browser, playwright, workers="block")
            await context.add_init_script(_NO_ANSWER)
            page: Page = await open_chat(context, working.address, working.token, working.run.id)
            await _settled(page)
            before: list[str] = await _queued(working)
            await _send(page, _WORDS)
            await _until_sent(working, [_WORDS])
            assert await _queued(working) == before
            await expect(page.locator(".outbox-row")).to_have_count(0)
            await context.close()
        finally:
            await browser.close()


async def test_a_mac_page_with_its_network_down_still_sends_to_the_dot_on_the_same_mac(
    login_env: dict[str, str],
) -> None:
    """``navigator.onLine`` is false on a Mac with no network while the Dot on it answers. What the outbox, the copies
    and the line do on a bad link is the phone's alone: a page with a pointer that hovers sends at once and says nothing
    of a link."""
    async with scene(login_env, "work") as working, async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(
            channel=working.runtime.config.browser.channel, headless=True
        )
        try:
            context: BrowserContext = await browser.new_context(viewport={"width": 1280, "height": 800})
            await context.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            await context.add_init_script("Object.defineProperty(Navigator.prototype, 'onLine', { get: () => false })")
            page: Page = await open_chat(context, working.address, working.token, working.run.id)
            await expect(page.locator(".composer textarea").first).to_be_visible(timeout=20_000)
            await _settled(page)
            before: list[str] = await _queued(working)
            await _send(page, _WORDS)
            await _until_sent(working, [_WORDS])
            assert await _queued(working) == before
            assert await page.locator(".outbox-row").count() == 0
            assert await page.locator(".link-line:not([hidden])").count() == 0
            await context.close()
        finally:
            await browser.close()


async def test_a_message_whose_answer_was_lost_after_the_daemon_took_it_is_one_message(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async with scene(login_env, "work") as working, async_playwright() as playwright:
        browser, context, page = await _phone_at_work(playwright, working, "block")
        try:
            before: list[str] = await _queued(working)
            placed = Mock(wraps=working.manager.steer_at_work)
            monkeypatch.setattr(working.manager, "steer_at_work", placed)
            attempts: list[str] = []
            retried = asyncio.Event()

            async def lose_the_answer(route: Route) -> None:
                if route.request.method != "POST":
                    await route.continue_()
                    return
                attempts.append(route.request.post_data or "")
                response = await route.fetch()
                assert response.ok and (await response.json())["steered_run_id"] == working.run.id
                if len(attempts) == 1:
                    # The daemon takes the message; its successful answer never reaches the page.
                    await route.abort("failed")
                    return
                await route.fulfill(response=response)
                retried.set()

            await page.route("**/api/threads/*/queue", lose_the_answer)
            await _send(page, _WORDS)
            # The page was told nothing came of it, kept the message, and sent it again with the same key.
            async with asyncio.timeout(20):
                await retried.wait()
            await expect(page.locator(".outbox-row")).to_have_count(0, timeout=30_000)
            assert len(attempts) == 2 and attempts[0] == attempts[1]
            # Both HTTP replies have now been computed. Counting placement calls detects a duplicate
            # even if the run has not yet read and recorded the second message.
            placed.assert_called_once()
            await _until_sent(working, [_WORDS])
            assert await _queued(working) == before
            await context.close()
        finally:
            await browser.close()


async def test_a_message_taken_back_to_be_edited_is_not_sent_and_one_that_waited_a_day_is_left_to_the_owner(
    login_env: dict[str, str],
) -> None:
    async with scene(login_env, "work") as working, async_playwright() as playwright:
        browser, context, page = await _phone_at_work(playwright, working)
        try:
            await keep_shell(page)
            await _settled(page)
            before: list[str] = await _queued(working)
            await context.set_offline(True)
            await _send(page, "A first thought.")
            await expect(page.locator(".outbox-row")).to_have_count(1)
            # Edit takes it back into the box; nothing is sent when the link returns.
            await page.locator(".outbox-row").get_by_role("button", name="Edit").click()
            await expect(page.locator(".outbox-row")).to_have_count(0)
            await expect(page.locator(".composer textarea").first).to_have_value("A first thought.")

            # A message that waited more than a day: the daemon has forgotten its key, so it is the owner's to resend.
            await _send(page, "An old thought.")
            await expect(page.locator(".outbox-row")).to_have_count(1)
            await page.evaluate(_MAKE_OLD)
            await page.reload()
            await context.set_offline(False)
            row = page.locator(".outbox-row")
            await expect(row).to_contain_text("Not sent", timeout=20_000)
            await expect(row).to_contain_text("waited more than a day")
            await expect(row.get_by_role("button", name="Send again")).to_be_visible()
            assert await _queued(working) == before
            assert await _sent(working) == []
            # Send again goes under a new key, once.
            await row.get_by_role("button", name="Send again").click()
            await expect(row).to_have_count(0, timeout=20_000)
            await _until_sent(working, ["An old thought."])
            assert await _queued(working) == before
            await context.close()
        finally:
            await browser.close()


async def test_an_answer_given_with_no_link_to_a_question_answered_meanwhile_says_so(login_env: dict[str, str]) -> None:
    async with scene(login_env, "ask") as asking, async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(
            channel=asking.runtime.config.browser.channel, headless=True
        )
        try:
            context: BrowserContext = await phone(browser, playwright)
            page: Page = await open_chat(context, asking.address, asking.token, asking.run.id)
            card = page.locator(".approval").first
            await expect(card).to_be_visible(timeout=20_000)
            await context.set_offline(True)
            await card.get_by_role("button", name="Not now").click()
            await expect(page.locator(".outbox-note")).to_contain_text("Your answer is waiting to send")
            # Meanwhile it was answered on the Mac.
            pending = [a for a in await asking.runtime.store.list_approvals("pending", 20) if a.run_id == asking.run.id]
            async with httpx.AsyncClient(
                base_url=f"{asking.address}/api", headers={"Authorization": f"Bearer {asking.token}"}, timeout=30
            ) as client:
                decided = await client.post(f"/approvals/{pending[0].id}/decision", json={"approve": True, "note": ""})
                assert decided.status_code == 200, decided.text
            await context.set_offline(False)
            await expect(page.locator(".toast")).to_contain_text(
                "was already answered when your answer reached Dot", timeout=20_000
            )
            await context.close()
        finally:
            await browser.close()


async def test_two_pages_of_one_browser_keep_a_message_each_with_no_link_and_each_is_sent_once(
    login_env: dict[str, str],
) -> None:
    """The pages share the outbox's store: the second page's write does not wipe the first's message, and both pages
    closed, a page opened with no link still shows both, which go once, in the order they were made, when it is back."""
    async with scene(login_env, "work") as working, async_playwright() as playwright:
        browser, context, first = await _phone_at_work(playwright, working)
        try:
            await keep_shell(first)
            await _settled(first)
            second: Page = await open_chat(context, working.address, working.token, working.run.id)
            await _settled(second)
            await context.set_offline(True)
            await _send(first, "From the first page.")
            await expect(first.locator(".outbox-row", has_text="From the first page.")).to_have_count(1)
            await _send(second, "From the second page.")
            await expect(second.locator(".outbox-row", has_text="From the second page.")).to_have_count(1)

            # Both pages are killed; a page opened with no link holds both messages.
            await first.close()
            await second.close()
            third: Page = await context.new_page()
            await third.goto(f"{working.address}/#/runs/{working.run.id}")
            rows = third.locator(".outbox-row")
            await expect(rows).to_have_count(2, timeout=20_000)
            await expect(rows.nth(0)).to_contain_text("From the first page.")
            await expect(rows.nth(1)).to_contain_text("From the second page.")
            assert await _sent(working) == []

            await context.set_offline(False)
            await expect(rows).to_have_count(0, timeout=20_000)
            await _until_received_once(working, ["From the first page.", "From the second page."])
            await context.close()
        finally:
            await browser.close()


async def test_a_message_the_browser_could_not_keep_is_not_told_as_kept_and_stays_in_the_box(
    login_env: dict[str, str],
) -> None:
    """With no link and a store that takes no write, the message is neither shown as waiting nor taken out of the box:
    a toast says it was not sent, and the words are still there to send when the link is back."""
    async with scene(login_env, "work") as working, async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(
            channel=working.runtime.config.browser.channel, headless=True
        )
        try:
            context: BrowserContext = await phone(browser, playwright)
            await context.add_init_script(_NO_WRITES)
            page: Page = await open_chat(context, working.address, working.token, working.run.id)
            await _settled(page)
            before: list[str] = await _queued(working)
            await context.set_offline(True)
            await _send(page, _WORDS)
            await expect(page.locator(".toast.error")).to_contain_text("could not keep your message", timeout=20_000)
            await expect(page.locator(".toast.error")).to_contain_text("still in the box")
            await expect(page.locator(".composer textarea").first).to_have_value(_WORDS)
            await expect(page.locator(".outbox-row")).to_have_count(0)
            assert await _sent(working) == []

            # The words were never lost: with the link back, they go from the box.
            await context.set_offline(False)
            await _send(page, _WORDS)
            await _until_sent(working, [_WORDS])
            assert await _queued(working) == before
            await context.close()
        finally:
            await browser.close()
