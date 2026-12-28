"""What the browser tools take out of a page is bounded where it is taken (item 3704), end to end in a real headless
Chrome: a page's and an element's text, a script's value and the answer to a background call came out whole, however
large, and were cut only for what the model was shown."""

import json
import re
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.browser.render import render_script_run
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import PageView, ScriptRun, TextView
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import BrowserError
from dotagent.core.secret_forms import held_forms

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server
# An element named by its label, so that a snapshot does not read its text, and a script that fills it and the page
# with more than the two million characters read of one, once the snapshot is taken.
_PAGE: str = """<!doctype html><title>Large</title><button id="long" aria-label="long">start</button>
<pre id="log"></pre>"""
_FILL: str = """() => {
  document.getElementById("long").textContent = "line of it\\n".repeat(200000);
  document.getElementById("long").style.whiteSpace = "pre";
  document.getElementById("log").textContent = "line of the log\\n".repeat(150000);
}"""
# The held value of the last test starts five characters before the end of what is read of the page's text.
_HELD: str = "held-session-value-123456"
_HELD_PAGE: str = f"""<!doctype html><title>Held</title><pre id="log"></pre>
<script>document.getElementById("log").textContent = "a".repeat(2000000 + 8192 - 5) + "{_HELD}";</script>"""
# A value whose longest form (each quote HTML-escaped) is many times longer than the margin read past the bound.
_LONG_HELD: str = "'" * 4096
_FILL_LOG: str = "() => { document.getElementById('log').textContent = %s; }"
_CALLS: str = """<!doctype html><title>Calls</title><p id="done"></p>
<script>
fetch("/said.json").then((r) => r.text())
  .then(() => fetch("/unsaid.json")).then((r) => r.text())
  .then(() => fetch("/small.json")).then((r) => r.text())
  .then(() => { document.getElementById("done").textContent = "all answered"; });
</script>"""
_LARGE_JSON: bytes = json.dumps({"rows": ["x" * 1000] * 5000}).encode()


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        pages: dict[str, tuple[str, bytes]] = {
            "/": ("text/html", _PAGE.encode()),
            "/held": ("text/html", _HELD_PAGE.encode()),
            "/calls": ("text/html", _CALLS.encode()),
            "/said.json": ("application/json", _LARGE_JSON),
            "/unsaid.json": ("application/json", _LARGE_JSON),
            "/small.json": ("application/json", b'{"ok": true}'),
        }
        media_type, body = pages.get(self.path, ("text/plain", b""))
        self.send_response(200)
        self.send_header("Content-Type", f"{media_type}; charset=utf-8")
        # One large answer says its length and one does not: the connection's end ends it.
        if self.path != "/unsaid.json":
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[BrowserSession]:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text("[browser]\nheadless = true\n", encoding="utf-8")  # noqa: ASYNC240
    config: BrowserConfig = load_config(settings).browser
    session: BrowserSession = BrowserSession(
        config,
        SERVER,
        tmp_path_factory.mktemp("profile"),
        tmp_path_factory.mktemp("downloads"),
        no_runs_at_work,
    )
    yield session
    await session.aclose()


async def test_the_text_of_a_page_and_of_an_element_is_read_to_a_bound_and_says_it_was_cut(
    browser: BrowserSession, site: str
) -> None:
    view: PageView = await browser.open_url("text", f"{site}/", True)
    long: re.Match[str] | None = re.search(r'button "long"[^\n]*\[ref=([^\]]+)\]', view.body)
    assert long is not None, view.body
    await browser.run_script("text", _FILL, 30.0, False)
    for ref in (None, long.group(1)):
        first: TextView = await browser.read_text("text", ref, 0, 200)
        assert 1_900_000 < first.total_chars <= 2_000_100, first.total_chars
        last: TextView = await browser.read_text("text", ref, first.total_chars - 200, 200)
        assert "Dot cut the text here" in last.text


async def test_a_value_held_back_is_not_left_in_part_at_the_cut(browser: BrowserSession, site: str) -> None:
    await browser.open_url("held", f"{site}/held", True)
    browser._cookie_values["held"] = {_HELD}
    first: TextView = await browser.read_text("held", None, 0, 200)
    end: TextView = await browser.read_text("held", None, first.total_chars - 400, 400)
    assert "Dot cut the text here" in end.text
    assert "held-" not in end.text


async def test_a_cut_text_of_characters_beyond_the_first_65536_says_it_was_cut(
    browser: BrowserSession, site: str
) -> None:
    """Chrome counts such a character as two, so the text that came was shorter than the bound (item 3841)."""
    await browser.open_url("emoji", f"{site}/", True)
    await browser.run_script("emoji", _FILL_LOG % "'😀'.repeat(9000) + 'a'.repeat(3000000)", 30.0, False)
    first: TextView = await browser.read_text("emoji", None, 0, 200)
    end: TextView = await browser.read_text("emoji", None, first.total_chars - 200, 200)
    assert "Dot cut the text here" in end.text


@pytest.mark.parametrize("before", [2_000_000 + 8192 - 20_000, 1_000_000 + 8192 - 20_000])
async def test_a_long_value_held_back_is_not_left_in_part_at_the_cut(
    browser: BrowserSession, site: str, before: int
) -> None:
    """The start of the longest form of a value is longer than the margin (item 3841), in a page and in a script."""
    form: str = held_forms([_LONG_HELD], 2)[0]
    assert len(form) > 20_000
    text: str = f"'a'.repeat({before}) + {json.dumps(form)} + 'a'.repeat(3000000)"
    await browser.open_url("long", f"{site}/", True)
    await browser.run_script("long", _FILL_LOG % text, 30.0, False)
    browser._cookie_values["long"] = {_LONG_HELD}
    first: TextView = await browser.read_text("long", None, 0, 200)
    end: TextView = await browser.read_text("long", None, first.total_chars - 40_000, 40_000)
    run: ScriptRun = await browser.run_script("long", f"() => ({{ kept: [{text}] }})", 30.0, False)
    for shown in (end.text, run.text):
        assert form[:12] not in shown
    assert run.cut and "Dot cut the text here" in end.text


async def test_masks_longer_than_what_they_hide_keep_a_cut_text_within_its_bound(
    browser: BrowserSession, site: str
) -> None:
    await browser.open_url("grown", f"{site}/", True)
    await browser.run_script("grown", _FILL_LOG % "'ABCD'.repeat(700000)", 30.0, False)
    browser._cookie_values["grown"] = {"ABCD"}
    assert (await browser.read_text("grown", None, 0, 200)).total_chars <= 2_000_100


@pytest.mark.parametrize(
    "script",
    [
        "() => 'x'.repeat(5000000)",
        "() => '\\x00'.repeat(900000)",
        "() => Array(300000).fill({ name: 'abcdefghij', more: ['klmnopqrst'] })",
        "() => ({ html: '<p>'.repeat(2000000), rest: 'y'.repeat(2000000) })",
        "() => new Map([['k', 'x'.repeat(5000000)]])",
        "() => new Set(['x'.repeat(5000000)])",
        "() => ({ m: new Map([['k', 'x'.repeat(5000000)]]) })",
    ],
)
async def test_a_script_value_is_cut_in_the_page_and_says_so(browser: BrowserSession, site: str, script: str) -> None:
    await browser.open_url("script", f"{site}/small.json", True)
    run: ScriptRun = await browser.run_script("script", script, 30.0, False)
    assert run.end == "value"
    assert 900_000 < len(run.text) <= 1_100_000, len(run.text)
    assert "Dot reads of one and was cut" in render_script_run(run, 30.0, "n", 4000, "browser_act")


async def test_a_script_value_within_the_bound_comes_as_it_did(browser: BrowserSession, site: str) -> None:
    await browser.open_url("values", f"{site}/small.json", True)
    run: ScriptRun = await browser.run_script(
        "values",
        "() => ({ list: [1, 'two', null], at: new Date(0), node: document.body, none: undefined })",
        10.0,
        False,
    )
    assert json.loads(run.text) == {
        "list": [1, "two", None],
        "at": "1970-01-01 00:00:00+00:00",
        "node": "ref: <Node>",
        "none": None,
    }
    binary: ScriptRun = await browser.run_script("values", "() => new Uint8Array(3000000)", 10.0, False)
    assert json.loads(binary.text) == "[3000000 bytes of binary data left out]"
    # A Map or a Set comes as the pairs or values JSON can hold, within the bound as cut past it (item 3996).
    collections: ScriptRun = await browser.run_script(
        "values", "() => ({ map: new Map([['k', 'v']]), set: new Set([1, 'two']) })", 10.0, False
    )
    assert json.loads(collections.text) == {"map": [["k", "v"]], "set": [1, "two"]}
    alone: ScriptRun = await browser.run_script("values", "() => new Map([['k', 'v']])", 10.0, False)
    assert json.loads(alone.text) == [["k", "v"]]


async def test_a_large_answer_of_a_background_call_is_refused_and_a_small_one_read(
    browser: BrowserSession, site: str
) -> None:
    await browser.open_url("calls", f"{site}/calls", True)
    await browser.wait_text("calls", "all answered", 20.0, True)
    for number in (0, 1):
        with pytest.raises(BrowserError, match="is over 4000000 bytes"):
            await browser.call_answer("calls", number, True)
    small: TextView = await browser.call_answer("calls", 2, True)
    assert json.loads(small.text) == {"ok": True}
