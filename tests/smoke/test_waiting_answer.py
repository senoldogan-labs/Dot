"""A run that stopped for what only the owner can give reads "Waiting on you", not "The task failed" (item 1061): its
answer, in the chat's earlier turns and in the run open at the bottom, says it waits and shows what Dot needs; a run
that failed with nothing asked of the owner still says it failed. The ask is said once per turn, in one attention block
after the answer, painted from the theme's tokens alone (item 2776). A real server on a scripted model."""

import asyncio
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Locator, Page, Route, async_playwright, expect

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
from dotagent.store.models import RunRecord
from dotagent.tools.meta import FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "waiting-answer-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
NEEDS: str = "The six-digit code the bank sent to your phone."


def _finish(answer: str, needs: str) -> ScriptedTurn:
    return ScriptedTurn(
        text="",
        calls=(
            ScriptedCall(tool=FINISH_TOOL, arguments={"answer": answer, "success": False, "needs_from_user": needs}),
        ),
    )


def _done(answer: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": answer, "success": True}),))


# A chat's turns: one that waits on the owner, one that failed, and one that waits, open at the bottom.
_CHAT: list[ScriptedTurn] = [
    _finish("The bank asks for a code.", NEEDS),
    _finish("The site is down.", ""),
    _finish("The bank asks for a code again.", NEEDS),
]
# A longer chat, whose first turn, waiting, is older than the turns the page reads at once (`READ_FIRST`, 6), and far
# enough above them that the chat, at its foot, is not near it: the chat holds it back with the turns of the page until
# "Load earlier activity" is asked for, and it is read once the reader goes up near it.
_LONG_CHAT: list[ScriptedTurn] = [_finish("The bank asks for a code.", NEEDS)] + [
    _done(f"Paid bill number {index}.") for index in range(13)
]
# The turns of the page a chat draws as it opens (historywindow.js DRAWN_TURNS).
_DRAWN: int = 6


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]"
        f'\ngoal_mode = false\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n'
        f'review = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _CHAT + _LONG_CHAT))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


async def _chat(manager: RunManager, turns: int) -> list[RunRecord]:
    """A chat of ``turns`` runs, each ended before the next starts."""
    runs: list[RunRecord] = []
    thread_id: str | None = None
    for index in range(turns):
        run: RunRecord = await manager.start(
            f"Question {index}: pay the bill.",
            "task",
            SCRIPTED_MODEL,
            thread_id,
            "test",
            None,
            None,
            "standard",
            None,
            "yolo",
            False,
            (),
        )
        thread_id = run.thread_id
        runs.append(run)
        async with asyncio.timeout(30):
            await manager.wait(run.id)
    return runs


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def thread(runtime: Runtime) -> AsyncIterator[tuple[str, list[RunRecord], list[RunRecord]]]:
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
        runs: list[RunRecord] = await _chat(manager, len(_CHAT))
        long_runs: list[RunRecord] = await _chat(manager, len(_LONG_CHAT))
        yield f"http://127.0.0.1:{port}", runs, long_runs
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()


async def test_a_run_that_needs_the_owner_reads_waiting_and_a_failed_one_failed(
    thread: tuple[str, list[RunRecord], list[RunRecord]], tmp_path: Path
) -> None:
    address, runs, _ = thread
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900}, color_scheme="dark")
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            await page.goto(ui_url(host, port, TOKEN))
            await page.goto(f"{address}/#/runs/{runs[-1].id}")
            await page.wait_for_selector(".run-main", timeout=15000)

            turns = page.locator(".history .turn")
            await expect(turns).to_have_count(2, timeout=15000)
            waited, failed = turns.nth(0), turns.nth(1)
            waiting_words: str = await _said(page, "outcome.waiting")
            failed_words: str = await _said(page, "outcome.failedAlert")
            await expect(waited.locator(".attention")).to_contain_text(NEEDS, timeout=15000)
            await expect(waited.locator(".attention")).to_have_count(1)
            await expect(waited.locator(".answer-alert")).to_have_count(0)
            await expect(waited.locator(".answer-foot")).to_contain_text(waiting_words)
            await expect(waited.get_by_text(failed_words)).to_have_count(0)
            await expect(failed.locator(".answer-alert")).to_have_text(failed_words)
            await expect(failed.locator(".attention")).to_have_count(0)

            # The run open at the bottom, drawn from its own events.
            timeline = page.locator(".timeline")
            await expect(timeline.locator(".attention")).to_have_count(1)
            await expect(timeline.locator(".attention")).to_contain_text(NEEDS)
            await expect(timeline.locator(".answer-alert")).to_have_count(0)
            await expect(timeline.locator(".answer-foot")).to_contain_text(waiting_words)
            await expect(timeline.get_by_text(failed_words)).to_have_count(0)
            # The line under it says Dot waits on what it asked, not only that the task stopped.
            await expect(page.get_by_text(await _said(page, "resume.asked"), exact=False)).to_be_visible()
            # The answer stands in the chat's column, styled by none of the page's states ("waiting" is the shell's).
            main = await page.locator(".run-main").bounding_box()
            answer = await timeline.locator("article.answer").bounding_box()
            assert main is not None and answer is not None
            assert main["x"] <= answer["x"] and answer["x"] + answer["width"] <= main["x"] + main["width"]
            await page.screenshot(path=str(tmp_path / "waiting.png"))
            assert errors == []
            await page.context.close()
        finally:
            await browser.close()


async def _said(page: Page, key: str) -> str:
    """The page's own words for ``key``: the test says what must show by the catalogue's key, never by the copy, so
    that a rewording of the sentence moves the page and the test together."""
    words: str = await page.evaluate("async (key) => (await import('/js/i18n.js')).t(key)", key)
    assert words and words != key, key
    return words


_THEMES: tuple[str, ...] = (
    "neutral",
    "paper",
    "clean",
    "rose",
    "grove",
    "ocean",
    "ember",
    "iris",
    "midnight",
    "nord",
    "solarized",
    "sepia",
    "forest",
    "graphite",
    "contrast",
)
# What the block paints with, as the browser resolves it and as the tokens say it should: each colour is read through
# a canvas pixel, so a `color-mix()` and a `light-dark()` come out as the plain rgb they draw as. The stylesheet's own
# rules of `.attention` are read too, to see that no colour in them is a literal.
_ATTENTION: str = r"""async ([theme, scheme]) => {
  const { chooseTheme, chooseScheme } = await import("/js/theme.js");
  chooseTheme(theme);
  chooseScheme(scheme);
  await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const pixel = (css) => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const context = canvas.getContext("2d");
    context.fillStyle = "#000";
    context.fillStyle = css;
    context.fillRect(0, 0, 1, 1);
    return Array.from(context.getImageData(0, 0, 1, 1).data.slice(0, 3));
  };
  const block = document.querySelector(".history .turn .attention");
  // The probe stands in the block itself, where the tokens are resolved as the block resolves them (the chat look makes
  // some of them again over its stage).
  const probe = document.createElement("span");
  block.append(probe);
  const token = (name) => {
    probe.style.color = `var(${name})`;
    return pixel(getComputedStyle(probe).color);
  };
  const tokens = {
    surface: token("--attention-surface"),
    line: token("--attention-line"),
    accent: token("--attention-accent"),
    quiet: token("--attention-ink-quiet"),
    ink: token("--attention-ink"),
  };
  probe.remove();
  const read = (node, property) => pixel(getComputedStyle(node)[property]);
  const rules = [];
  for (const sheet of document.styleSheets) {
    for (const rule of sheet.cssRules) {
      if (rule instanceof CSSStyleRule && /(^|,\s*)\.attention([\s.>:,[]|$)/.test(rule.selectorText)) {
        rules.push(rule.cssText);
      }
    }
  }
  return {
    surface: read(block, "backgroundColor"),
    line: read(block, "borderTopColor"),
    icon: read(block.querySelector(".icon"), "color"),
    title: read(block.querySelector(".attention-title"), "color"),
    words: read(block.querySelector(".attention-words p"), "color"),
    tokens,
    rules,
  };
}"""
_ANSWER_BEFORE_BLOCK: str = """(turn) => {
  const block = turn.querySelector(".attention");
  return block.compareDocumentPosition(turn.querySelector("article.answer"));
}"""
_UNVERIFIED_IN_ANSWER: str = """async (turn) => {
  const { attentionBlock } = await import("/js/attentionblock.js");
  const answer = turn.querySelector("article.answer");
  const words = answer.querySelector(":scope > :not(.turn-face)");
  const block = attentionBlock({ title: "Not verified", iconName: "alert" });
  answer.insertBefore(block, words);
  const seen = {
    blockLeft: Math.round(block.getBoundingClientRect().left),
    wordsLeft: Math.round(words.getBoundingClientRect().left),
    space: Math.round(words.getBoundingClientRect().top - block.getBoundingClientRect().bottom),
  };
  block.remove();
  return seen;
}"""
_LITERAL_COLOUR: re.Pattern[str] = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|\boklch\(|\bwhite\b|\bblack\b")


def _luminance(rgb: list[int]) -> float:
    def channel(value: int) -> float:
        c: float = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(value) for value in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(one: list[int], other: list[int]) -> float:
    lighter, darker = sorted((_luminance(one), _luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


async def test_a_waiting_turn_has_one_attention_block_painted_from_the_theme_tokens_in_every_theme(
    thread: tuple[str, list[RunRecord], list[RunRecord]], tmp_path: Path
) -> None:
    """One ask, one block (item 2776): the waiting turn holds a single attention block that says what Dot needs, after
    its answer, with the status in the answer's foot and no card over the answer. Its colours are the theme's tokens
    (the stylesheet holds no literal colour for it, and what it paints is what `--attention-*` resolve to), and it
    reads at 4.5:1 in every theme, light and dark."""
    address, runs, _ = thread
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    short: list[str] = []
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            await page.goto(ui_url(host, port, TOKEN))
            await page.goto(f"{address}/#/runs/{runs[-1].id}")
            await page.wait_for_selector(".run-main", timeout=15000)
            waited = page.locator(".history .turn").nth(0)
            await expect(waited.locator(".attention")).to_have_count(1, timeout=15000)
            needs_title: str = await _said(page, "outcome.needs")
            waiting_words: str = await _said(page, "outcome.waiting")
            for scheme in ("light", "dark"):
                for theme in _THEMES:
                    seen = await page.evaluate(_ATTENTION, [theme, scheme])
                    where: str = f"{theme} {scheme}"
                    # One block, saying the ask once; the status is the foot's, and no card stands over the answer.
                    block = waited.locator(".attention")
                    await expect(block).to_have_count(1)
                    await expect(block.locator(".attention-title")).to_have_text(needs_title)
                    await expect(waited.get_by_text(needs_title)).to_have_count(1)
                    await expect(waited.get_by_text(NEEDS)).to_have_count(1)
                    await expect(waited.get_by_text(waiting_words)).to_have_count(1)
                    await expect(waited.locator(".answer-foot").get_by_text(waiting_words)).to_have_count(1)
                    await expect(waited.locator(".answer-alert")).to_have_count(0)
                    order = await waited.evaluate(_ANSWER_BEFORE_BLOCK)
                    assert order & 2, f"{where}: the block does not follow the answer"
                    # What it paints is what its tokens say, and the sheet names no literal colour.
                    assert seen["surface"] == seen["tokens"]["surface"], (where, seen)
                    assert seen["line"] == seen["tokens"]["line"], (where, seen)
                    assert seen["icon"] == seen["tokens"]["accent"], (where, seen)
                    assert seen["title"] == seen["tokens"]["quiet"], (where, seen)
                    assert seen["words"] == seen["tokens"]["ink"], (where, seen)
                    assert seen["rules"], "no rule of .attention in the stylesheets"
                    for rule in seen["rules"]:
                        assert _LITERAL_COLOUR.search(rule) is None, (where, rule)
                    # Reads at 4.5:1: the ask, the title and the icon on the block's own surface.
                    for part in ("words", "title", "icon"):
                        ratio: float = _contrast(seen[part], seen["surface"])
                        if ratio < 4.5:
                            short.append(f"{where}: {part} on the block {ratio:.2f} < 4.5")
                    await block.scroll_into_view_if_needed()
                    await page.screenshot(path=str(tmp_path / f"attention-{theme}-{scheme}.png"))
            # The title-only block a not verified answer draws inside its answer starts where the answer's words
            # start and stands clear of them: it neither touches nor overlaps the first line.
            placed = await waited.evaluate(_UNVERIFIED_IN_ANSWER)
            assert placed["blockLeft"] == placed["wordsLeft"], placed
            assert placed["space"] > 0, placed
            assert errors == []
            await page.context.close()
        finally:
            await browser.close()
    assert short == [], short


# A run not verified or partly done that also asks the owner for something (item 2837): the page's own timeline draws it
# as the run ends under the reader's eyes, and the history draws it again from the events of a chat opened later. Each
# draws one attention block, the status its title over the ask, never one over the answer and one under it.
_NOT_VERIFIED_ASKS: str = """async ([reason, needs]) => {
  const { createTimeline } = await import("/js/timeline.js");
  const { earlierTurns } = await import("/js/history.js");
  const noop = () => undefined;
  const callbacks = Object.fromEntries(
    ["onGrow", "onPlan", "onStats", "onScaffold", "onSetup", "onCalls", "onTool", "onMemory", "onCompacted",
     "onRunStatus", "onAnswer", "onImage", "onQuestionLeft", "onHeld", "onBrowserStep", "onGoalFiles",
     "onGoalPicks", "onUseHere", "onAsk", "onAnswered", "onDotReaction", "onReactionHold"]
      .map((name) => [name, noop]));
  const blocks = (root) => [...root.querySelectorAll(".attention")].map((block) => ({
    title: block.querySelector(".attention-title").textContent,
    words: block.querySelector(".attention-words")?.textContent ?? null,
    inAnswer: block.parentElement.classList.contains("answer"),
  }));
  const shown = (root) => ({
    alerts: root.querySelectorAll(".answer-alert").length,
    answers: [...root.querySelectorAll("article.answer")].map((answer) => answer.textContent),
    page: root.textContent,
  });
  const finished = { status: "failed", result: "Forms filled.", needs, end_reason: reason };
  const timeline = createTimeline({
    rootRunId: "run_a", actorId: "dot", startedAt: 1, revealing: () => false, actor: { name: "Dot" }, ...callbacks });
  document.body.append(timeline.element);
  timeline.push({ id: 1, run_id: "run_a", ts: 2, kind: "run_finished", data: finished });
  const live = blocks(timeline.element);
  const liveShown = shown(timeline.element);
  timeline.element.remove();
  const past = {
    id: "run_a", thread_id: "thr_1", goal: "Fill the forms", mode: "task", model: "m", status: "failed",
    created_at: 1, finished_at: 3, result: "Forms filled.", parent_run_id: null, source: "ui", agent_id: null,
    end_reason: reason };
  const events = [{ id: 1, run_id: "run_a", ts: 3, kind: "run_finished", data: finished }];
  const read = new Map([["run_a", { events }]]);
  const history = earlierTurns(
    { earlier: [past], read, cut: false, from: null, threadId: "thr_1", ended: [] }, () => null,
    new AbortController().signal);
  document.body.append(history);
  await new Promise((resolve) => setTimeout(resolve, 300));
  const reopened = blocks(history);
  const reopenedShown = shown(history);
  history.remove();
  return { live, reopened, liveShown, reopenedShown };
}"""


async def test_a_turn_not_verified_that_asks_the_owner_has_one_attention_block_live_and_reopened(
    thread: tuple[str, list[RunRecord], list[RunRecord]],
) -> None:
    """One block holds both (item 2837): the status as its title and the ask under it, after the answer, for each way a
    run ends not verified and for a partly done one, as the run ends and in a chat opened afterwards; with nothing
    asked, the status stands alone inside the answer as before."""
    address, _, _ = thread
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    # The key of the words each way of ending puts over its ask (messages.js `UNVERIFIED_ALERTS`).
    title_keys: dict[str, str] = {
        "unverified": "outcome.unverifiedAlert",
        "unmet_evidence": "outcome.unmetAlert",
        "partial": "outcome.partialAlert",
    }
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            await page.goto(ui_url(host, port, TOKEN))
            await page.wait_for_selector(".run-main, .home", timeout=15000)
            for reason, key in title_keys.items():
                title: str = await _said(page, key)
                asked = await page.evaluate(_NOT_VERIFIED_ASKS, [reason, NEEDS])
                for way in ("live", "reopened"):
                    drawn = asked[way]
                    assert len(drawn) == 1, (reason, way, drawn)
                    assert drawn[0]["title"] == title, (reason, way, drawn)
                    assert drawn[0]["words"] == NEEDS, (reason, way, drawn)
                    assert drawn[0]["inAnswer"] is False, (reason, way, drawn)
                alone = await page.evaluate(_NOT_VERIFIED_ASKS, [reason, ""])
                for way in ("live", "reopened"):
                    assert [(b["words"], b["inAnswer"]) for b in alone[way]] == [(None, True)], (reason, way, alone)
            assert errors == []
            await page.context.close()
        finally:
            await browser.close()


async def test_a_run_the_goal_checks_own_trouble_ended_reads_as_a_plain_finished_answer_live_and_reopened(
    thread: tuple[str, list[RunRecord], list[RunRecord]],
) -> None:
    """The check's own trouble is no card (item 2981): a run stored failed with a malformed verdict, a refusal of the
    provider or a check that could not run draws its answer as a finished one, as the run ends and in a chat opened
    afterwards, with no attention block, no failure line and no "Not verified"; a check that found the evidence not
    enough still says so."""
    address, _, _ = thread
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            await page.goto(ui_url(host, port, TOKEN))
            await page.wait_for_selector(".run-main, .home", timeout=15000)
            unverified_words: str = await _said(page, "outcome.unverified")
            failed_words: str = await _said(page, "outcome.failedAlert")
            for reason in ("malformed_verdict", "provider_refusal", "unavailable", "goal_check_unavailable"):
                drawn = await page.evaluate(_NOT_VERIFIED_ASKS, [reason, ""])
                for way in ("liveShown", "reopenedShown"):
                    shape = drawn[way]
                    assert shape["alerts"] == 0, (reason, way, shape)
                    assert shape["page"].count("Forms filled.") == 1, (reason, way, shape)
                    assert unverified_words not in shape["page"], (reason, way, shape)
                    assert failed_words not in shape["page"], (reason, way, shape)
                for way in ("live", "reopened"):
                    assert drawn[way] == [], (reason, way, drawn[way])
            unmet = await page.evaluate(_NOT_VERIFIED_ASKS, ["unmet_evidence", ""])
            assert unverified_words in unmet["liveShown"]["page"], unmet
            assert errors == []
            await page.context.close()
        finally:
            await browser.close()


# A browser without scroll anchoring, as Safari is up to 26.4 (caniuse.com/css-overflow-anchor): the page keeps the
# reader's place itself there (item 708).
_NO_ANCHORING: str = """(() => {
  const supports = CSS.supports.bind(CSS);
  CSS.supports = (property, value) =>
    property === 'overflow-anchor' ? false : value === undefined ? supports(property) : supports(property, value);
  const sheet = new CSSStyleSheet();
  sheet.replaceSync('* { overflow-anchor: none !important; }');
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
})()"""


async def test_what_an_earlier_turn_needs_goes_in_above_what_is_read_without_moving_it(
    thread: tuple[str, list[RunRecord], list[RunRecord]],
) -> None:
    """A turn older than those read at once is read when the reader comes near it: its "Waiting on you" and what Dot
    needs go in above what is read and move it nowhere, with the browser's scroll anchoring and without it (item 708).
    On a phone, where the conversation scrolls in its own box."""
    address, _, runs = thread
    host, port = "127.0.0.1", int(address.rpartition(":")[2])

    async def late(route: Route) -> None:
        await asyncio.sleep(1.0)
        await route.continue_()

    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            for anchoring in (True, False):
                context = await browser.new_context(
                    viewport={"width": 390, "height": 420}, color_scheme="light", reduced_motion="reduce"
                )
                page: Page = await context.new_page()
                await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
                if not anchoring:
                    await page.add_init_script(_NO_ANCHORING)
                await page.route(f"**/api/runs/{runs[0].id}/events*", late)
                await page.goto(ui_url(host, port, TOKEN))
                await page.goto(f"{address}/#/runs/{runs[-1].id}")
                await expect(page.locator(".timeline .answer").last).to_be_visible(timeout=15000)
                turns: Locator = page.locator(".history .turn")
                await expect(turns).to_have_count(_DRAWN, timeout=15000)
                # The rest of the page the chat read waits for "Load earlier activity": it is drawn when asked for,
                # above the turn the chat keeps in place, so the reader stays at the foot and the first turn, waiting,
                # stays far above it.
                await page.locator(".history > .load-earlier").evaluate("(pill) => pill.click()")
                await expect(turns).to_have_count(len(runs) - 1, timeout=15000)
                await turns.last.scroll_into_view_if_needed()
                await page.wait_for_timeout(500)
                # The reader goes up to the second turn's answer, at the top of what is seen: the first turn is just
                # above it, near enough to be read.
                read: Locator = page.locator(".history .turn").nth(1).locator(".answer")
                await read.evaluate("(node) => node.scrollIntoView({ block: 'start' })")
                await page.wait_for_timeout(200)
                landed = await read.bounding_box()
                assert landed is not None
                assert await page.locator(".history .attention").count() == 0, "read before the reader came near it"
                await expect(page.locator(".history .attention")).to_have_count(1, timeout=15000)
                await page.wait_for_timeout(300)
                after = await read.bounding_box()
                assert after is not None
                assert abs(after["y"] - landed["y"]) <= 2, (anchoring, landed, after)
                await context.close()
        finally:
            await browser.close()
