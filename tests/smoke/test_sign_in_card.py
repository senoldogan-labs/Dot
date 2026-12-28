"""A website's login typed on a run's card (item 4378), on a real server with a scripted model and a headless Chrome:
the run asks for the login of the page its tab is on, the owner answers on the card's route, and Dot types it into that
page's fields. Neither value is in what the model is sent, an event, an approval, the database or a log; no command of
the chat gets it; and it is filled on no other site. Kept on the card, it is a login of Dot's vault. The pages are
served on this Mac over plain http, which fills as https does, and the vault's Keychain is a dictionary."""

import asyncio
import dataclasses
import json
import re
import threading
import time
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
import structlog
from pydantic import SecretStr
from vault_stand_ins import MemorySecretStore

from dotagent.agent.held_secrets import HOLD_S, held_secrets, held_sign_ins, held_values, save_sign_in
from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.logs import configure_logging
from dotagent.core.paths import ensure_layout
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply, ToolCall
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.secrets import mask_filled
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.maintenance import maintain_store
from dotagent.store.models import ApprovalRecord, EventRecord, ThreadRecord, VaultRecord
from dotagent.tools import browser as browser_tools
from dotagent.tools.meta import FINISH_TOOL
from dotagent.vault.items import LoginDraft, VaultItems
from dotagent.vault.onepassword import Login

pytestmark = [pytest.mark.browser, pytest.mark.asyncio]

TOKEN: str = "sign-in-card-token"
USERNAME: str = "made-up-owner-4378@example.com"
PASSWORD: str = "Made-up-Passw0rd-4378"
OLD_PASSWORD: str = "Made-up-earlier-4378"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 60.0
_PAGE: bytes = b"""<!doctype html><title>Sign in</title><h1>Sign in</h1>
<form action="/received" method="post">
<label>Email <input name="user" autocomplete="username"></label>
<label>Password <input name="pass" type="password" autocomplete="current-password"></label>
<button type="submit">Sign in</button></form>
<label>Card <input name="card" autocomplete="cc-number"></label>
<label>Expiry date <input name="f2"></label><input id="cardnumber" aria-label="Digits">
<label>Month <input name="expMonth" type="password"></label>
<label>Password or security code (expires every 90 days) <input id="expiredPassword" type="password"></label>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(_PAGE)))
        self.end_headers()
        self.wfile.write(_PAGE)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def port() -> Iterator[int]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield int(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()


def _turn(tool: str, **arguments: str | bool) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=dict(arguments)),))


def _finish(success: bool) -> ScriptedTurn:
    return ScriptedTurn(
        text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": success}),)
    )


# The answer of the main model where Dot has it judge a step (yolo, after outside content was read).
_APPROVE: ScriptedTurn = _turn("review_decision", decision="approve", reason="The user asked for it.")
_ASK: ScriptedTurn = _turn("ask_secret", label="The login", why="To read the orders.", sign_in=True)


class _Reader(ScriptedProvider):
    """A scripted model that reads: an argument ``ref:<label>`` becomes the ref the latest page view it was sent gave
    the field of that label. ``sent`` is everything it was sent."""

    def __init__(self, turns: list[ScriptedTurn]) -> None:
        super().__init__(_PROVIDER, turns)
        self.sent: list[str] = []

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.sent.extend(message.content for message in request.messages)
        if any(tool.name == "review_decision" for tool in request.tools):
            return await ScriptedProvider(_PROVIDER, [_APPROVE]).complete(request, sink)
        reply: ModelReply = await super().complete(request, sink)
        calls: list[ToolCall] = [
            call.model_copy(update={"arguments": {name: self._ref(value) for name, value in call.arguments.items()}})
            for call in reply.tool_calls
        ]
        return reply.model_copy(update={"tool_calls": tuple(calls)})

    def _ref(self, value: object) -> object:
        if not isinstance(value, str) or not value.startswith("ref:"):
            return value
        label: str = re.escape(value.removeprefix("ref:"))
        found: list[str] = re.findall(rf'"{label}"[^\n]*?\[ref=([^\]]+)\]', "\n".join(self.sent))
        assert found, self.sent[-3:]
        return found[-1]


@dataclasses.dataclass(frozen=True)
class _Served:
    runtime: Runtime
    manager: RunManager
    client: httpx.AsyncClient
    keychain: MemorySecretStore
    onepassword: "_OnePassword"
    home: Path
    logs: Path


class _OnePassword:
    """1Password as a list of logins, none until a test offers some."""

    def __init__(self) -> None:
        self.offered: tuple[Login, ...] = ()

    async def logins(self, token: str) -> tuple[Login, ...]:
        return self.offered


@pytest_asyncio.fixture
async def served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> AsyncIterator[_Served]:
    home: Path = tmp_path / "home"
    logs: Path = tmp_path / "logs"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(logs))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    # A test whose run must not wait for its card long gives the seconds as its parameter.
    waits_s: float | None = getattr(request, "param", None)
    policy: str = "" if waits_s is None else f"[policy]\napproval_timeout_s = {waits_s}\n\n"
    (home / "config.toml").write_text(
        f"{policy}[browser]\nheadless = true\nkeep_tabs_after_run_s = 600\n\n[agent]\ngoal_mode = false\n\n"
        f'[models]\nmain = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false',
        encoding="utf-8",
    )
    configure_logging("debug", True, logs / "dot.log", mask_filled)
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    keychain: MemorySecretStore = MemorySecretStore()
    onepassword: _OnePassword = _OnePassword()
    runtime: Runtime = dataclasses.replace(built, vault_items=VaultItems(built.store, keychain), vault=onepassword)
    manager: RunManager = RunManager(runtime)
    stopping: asyncio.Event = asyncio.Event()
    listener = bind_listener("127.0.0.1", 0)
    bound: int = listener.getsockname()[1]
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=bound,
        started_at=time.time(),
        stopping=stopping,
    )
    server: DotServer = DotServer(serving_config(create_app(context)), stopping)
    serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    async with asyncio.timeout(_WAIT_S):
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(0.05)
    try:
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{bound}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_WAIT_S
        ) as client:
            yield _Served(runtime, manager, client, keychain, onepassword, home, logs)
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()
        await close_runtime(built)
        structlog.reset_defaults()


async def _card(client: httpx.AsyncClient, status: str, severity: str) -> dict[str, object]:
    async with asyncio.timeout(_WAIT_S):
        while True:
            found = (await client.get("/api/approvals", params={"status": status, "limit": 10})).json()
            for record in found:
                if record["severity"] == severity:
                    return record
            await asyncio.sleep(0.05)


async def _run_after(runtime: Runtime, thread_id: str, first: str) -> str:
    """The run that goes on in the chat once its card was saved."""
    async with asyncio.timeout(_WAIT_S):
        while True:
            newest: str = (await runtime.store.list_runs(1, thread_id))[0].id
            if newest != first:
                return newest
            await asyncio.sleep(0.05)


async def _results(runtime: Runtime, run_id: str, tool: str) -> list[EventRecord]:
    events: list[EventRecord] = await runtime.store.list_events(run_id, 0, 500)
    return [event for event in events if event.kind == "tool_result" and event.data.get("tool") == tool]


async def _inputs(runtime: Runtime, thread_id: str) -> list[str]:
    page = runtime.browser._threads[thread_id].tabs[0].page
    return [await page.locator("input[name=user]").input_value(), await page.locator("input[name=pass]").input_value()]


def _files_holding(folders: list[Path], value: str) -> list[Path]:
    """The files that hold ``value``, Chrome's own profile aside: what a page's form holds is Chrome's to keep."""
    return [
        file
        for folder in folders
        for file in sorted(folder.rglob("*"))
        if file.is_file() and "browser-profile" not in str(file) and value.encode() in file.read_bytes()
    ]


async def _nowhere_but_the_chats_file(served: _Served, model: _Reader, run_ids: list[str], thread_id: str) -> None:
    for value in (USERNAME, PASSWORD):
        assert not [text for text in model.sent if value in text], "the model was sent it"
        for run_id in run_ids:
            for event in await served.runtime.store.list_events(run_id, 0, 500):
                assert value not in json.dumps(event.data), event.kind
        approvals: list[ApprovalRecord] = await served.runtime.store.list_approvals(None, 50)
        assert all(value not in record.model_dump_json() for record in approvals)
    holding: list[Path] = await asyncio.to_thread(_files_holding, [served.home, served.logs], PASSWORD)
    assert holding == [served.home / "held-secrets" / f"{thread_id}.json"], holding


async def test_a_login_typed_on_the_card_is_filled_on_its_site_and_read_by_nobody(served: _Served, port: int) -> None:
    site: str = f"http://127.0.0.1:{port}"
    login: str = f"signin:{site}"
    model: _Reader = _Reader(
        [
            _ASK,
            _turn("browser_open", url=f"{site}/signin"),
            _ASK,
            # What the card gave is a login: a field the page marks as a payment card's takes none of it, nor one whose
            # name or label says a card's number or expiry.
            _turn("browser_fill_login", login=login, username="ref:Card"),
            _turn("browser_fill_login", login=login, username="ref:Expiry date"),
            _turn("browser_fill_login", login=login, username="ref:Digits"),
            _turn("browser_fill_login", login=login, password="ref:Month"),
            # A sign-in of two steps: the username, then the password, neither asked about.
            _turn("browser_fill_login", login=login, username="ref:Email"),
            _turn("browser_fill_login", login=login, password="ref:Password"),
            _turn("browser_snapshot"),
            # Each was typed: the next fill of either asks as any fill of a saved login does. A password's box whose
            # words are a password's own takes it.
            _turn("browser_fill_login", login=login, username="ref:Email"),
            _turn("browser_fill_login", login=login, password="ref:Password or security code (expires every 90 days)"),
            _turn("browser_snapshot"),
            _ASK,
            _finish(True),
        ]
    )
    await served.runtime.router.register(_PROVIDER, model)
    started = await served.client.post("/api/runs", json={"goal": "Read my orders", "approvals": "ask"})
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    thread_id: str = started.json()["thread_id"]
    card: dict[str, object] = await _card(served.client, "pending", "secret")
    args = card["args"]
    assert isinstance(args, dict)
    host: str = f"127.0.0.1:{port}"
    assert args["label"] == card["summary"] == f"Sign in to {host}"
    assert args["why"] == (
        f"Dot types this into {host} only and never shows the password to the model. A command of a yolo or free run "
        "could read the file it is held in for 24 hours. If you keep it, it is filled like your other saved passwords."
        "\n\nTo read the orders."
    )
    assert [(field["name"], field["kind"], field["label"]) for field in args["fields"]] == [
        ("USERNAME", "text", f"Username for {host}"),
        ("PASSWORD", "secret", f"Password for {host}"),
    ]
    assert args["sign_in"] == {"website": site, "username": ""} and "name" not in args
    # Neither a yes with no value nor the password sent as a message is taken.
    for refused in ({"approve": True, "note": ""}, {"approve": False, "note": PASSWORD}):
        plain = await served.client.post(f"/api/approvals/{card['id']}/decision", json=refused)
        assert plain.status_code == 422, plain.text
    given = await served.client.post(
        f"/api/approvals/{card['id']}/secret",
        json={"answers": [{"name": "USERNAME", "value": USERNAME}, {"name": "PASSWORD", "value": PASSWORD}]},
    )
    assert given.status_code == 200, given.text
    assert (given.json()["status"], given.json()["note"], given.json()["not_kept"]) == ("approved", "", [])
    # The owner's answer was the question for one fill of each part; the two fills after those ask.
    asked_again: list[object] = []
    for part in ("username", "password"):
        fill: dict[str, object] = await _card(served.client, "pending", "high")
        assert fill["tool"] == "browser_fill_login" and f"into this page: {part} " in str(fill["summary"]), fill
        asked_again.append(fill["id"])
        yes = await served.client.post(f"/api/approvals/{fill['id']}/decision", json={"approve": True})
        assert yes.status_code == 200, yes.text
    async with asyncio.timeout(_WAIT_S):
        assert (await served.manager.wait(run_id)).status == "done"
    approvals: list[ApprovalRecord] = await served.runtime.store.list_approvals(None, 50)
    assert sorted(str(record.id) for record in approvals if record.severity == "high") == sorted(map(str, asked_again))
    before, after, again = [str(event.data["text"]) for event in await _results(served.runtime, run_id, "ask_secret")]
    assert "open the site's sign-in page" in before, before
    assert login in after and "typed the login" in after, after
    assert "No card was opened" in again and login in again, again
    fills: list[EventRecord] = await _results(served.runtime, run_id, "browser_fill_login")
    into_cards, unasked, later = fills[:4], fills[4:6], fills[6:]
    for refused_fill in into_cards:
        assert not refused_fill.data["ok"] and "payment card's field" in str(refused_fill.data["text"]), refused_fill
    assert [(one.data["ok"], one.data["decision"]["source"]) for one in unasked] == [(True, "card")] * 2, unasked
    assert [one.data["ok"] for one in later] == [True, True], later
    page = served.runtime.browser._threads[thread_id].tabs[0].page
    for selector in ("input[name=card]", "input[name=f2]", "#cardnumber", "input[name=expMonth]"):
        assert await page.locator(selector).input_value() == "", selector
    assert await _inputs(served.runtime, thread_id) == [USERNAME, PASSWORD]
    assert await page.locator("#expiredPassword").input_value() == PASSWORD
    # No command of the chat gets it, it is no secret of the chat by name, and nothing went into the vault.
    assert held_values(thread_id) == {} and held_secrets(thread_id) == []
    assert served.keychain.kept == {} and await served.runtime.vault_items.items() == []
    await _nowhere_but_the_chats_file(served, model, [run_id], thread_id)


async def test_a_login_kept_on_a_left_card_replaces_the_saved_one_and_fills_on_no_other_site(
    served: _Served, port: int
) -> None:
    site: str = f"http://127.0.0.1:{port}"
    login: str = f"signin:{site}"
    ask: ScriptedTurn = _turn("ask_secret", label="The login", why="Orders.", sign_in=True, username=USERNAME)
    again: ScriptedTurn = _turn(
        "ask_secret", label="The login", why="Orders.", sign_in=True, username=USERNAME, replace=True
    )
    fill: ScriptedTurn = _turn("browser_fill_login", login=login, username="ref:Email", password="ref:Password")
    old: VaultRecord = await served.runtime.vault_items.create(
        LoginDraft(
            kind="login",
            website=site,
            username=USERNAME,
            password=SecretStr(OLD_PASSWORD),
            notes=SecretStr("My own note."),
        )
    )
    model: _Reader = _Reader(
        [
            _turn("browser_open", url=f"{site}/signin"),
            # The vault has a login for the page: it is named, and the card opens only once the run says it is wrong.
            ask,
            again,
            _finish(False),
            # The run the saved card starts.
            _turn("browser_open", url=f"{site}/signin"),
            fill,
            _turn("browser_snapshot"),
            _turn("browser_open", url=f"http://localhost:{port}/signin"),
            fill,
            _finish(True),
        ]
    )
    await served.runtime.router.register(_PROVIDER, model)
    # A yolo run waits for no card: the card is left and the run goes on.
    started = await served.client.post("/api/runs", json={"goal": "Read my orders", "approvals": "yolo"})
    assert started.status_code == 201, started.text
    first: str = started.json()["id"]
    thread_id: str = started.json()["thread_id"]
    async with asyncio.timeout(_WAIT_S):
        await served.manager.wait(first)
    card: dict[str, object] = await _card(served.client, "left", "secret")
    args = card["args"]
    assert isinstance(args, dict)
    assert args["label"] == f"Sign in to 127.0.0.1:{port} as {USERNAME}" and args["name"] == "PASSWORD"
    assert [field.get("saved") for field in args["fields"]] == [True]
    named, _ = await _results(served.runtime, first, "ask_secret")
    assert "No card was opened" in str(named.data["text"]) and old.id in str(named.data["text"]), named.data
    given = await served.client.post(f"/api/approvals/{card['id']}/secret", json={"value": PASSWORD, "keep": True})
    assert given.status_code == 200, given.text
    assert given.json()["not_kept"] == []
    second: str = await _run_after(served.runtime, thread_id, first)
    async with asyncio.timeout(_WAIT_S):
        assert (await served.manager.wait(second)).status == "done"
    filled, elsewhere = await _results(served.runtime, second, "browser_fill_login")
    assert filled.data["ok"], filled.data
    assert not elsewhere.data["ok"] and f"is for {site}" in str(elsewhere.data["text"]), elsewhere.data
    assert await _inputs(served.runtime, thread_id) == ["", ""], "the other site's fields stay empty"
    kept: list[VaultRecord] = await served.runtime.vault_items.items()
    assert [(record.kind, record.website, record.username) for record in kept] == [("login", site, USERNAME)]
    assert kept[0].id == old.id
    notes: str = served.keychain.kept[old.id].pop("notes")
    assert served.keychain.kept == {old.id: {"password": PASSWORD}}
    assert notes.startswith("My own note.\nReplaced on ") and notes.endswith(f"earlier password: {OLD_PASSWORD}")
    assert [(one.website, one.item_id) for one in held_sign_ins(thread_id, time.time())] == [(site, kept[0].id)]
    # The username is the run's own word here; the password is nowhere.
    assert not [text for text in model.sent if PASSWORD in text]
    for run_id in (first, second):
        for event in await served.runtime.store.list_events(run_id, 0, 500):
            assert PASSWORD not in json.dumps(event.data), event.kind
    approvals: list[ApprovalRecord] = await served.runtime.store.list_approvals(None, 50)
    assert all(PASSWORD not in record.model_dump_json() for record in approvals)
    holding: list[Path] = await asyncio.to_thread(_files_holding, [served.home, served.logs], PASSWORD)
    assert holding == [served.home / "held-secrets" / f"{thread_id}.json"], holding


@pytest.mark.parametrize("served", [1.0], indirect=True)
async def test_a_new_card_closes_the_old_one_and_its_run_fills_once_unasked(served: _Served, port: int) -> None:
    site: str = f"http://127.0.0.1:{port}"
    login: str = f"signin:{site}"
    await served.runtime.vault_items.create(
        LoginDraft(kind="login", website=site, username="somebody-else", password=SecretStr(OLD_PASSWORD))
    )
    ask: ScriptedTurn = _turn("ask_secret", label="The login", why="Orders.", sign_in=True, replace=True)
    model: _Reader = _Reader(
        [
            _turn("browser_open", url=f"{site}/signin"),
            ask,
            ask,
            _finish(False),
            # The run the saved card starts, in ask mode.
            _turn("browser_open", url=f"{site}/signin"),
            _turn("browser_fill_login", login=login, username="ref:Email", password="ref:Password"),
            _turn("browser_snapshot"),
            _finish(True),
        ]
    )
    await served.runtime.router.register(_PROVIDER, model)
    started = await served.client.post("/api/runs", json={"goal": "Read my orders", "approvals": "ask"})
    first: str = started.json()["id"]
    thread_id: str = started.json()["thread_id"]
    async with asyncio.timeout(_WAIT_S):
        await served.manager.wait(first)
    card: dict[str, object] = await _card(served.client, "left", "secret")
    args = card["args"]
    assert isinstance(args, dict)
    # The account is typed on the card and the vault has a login for the site: keeping may replace it, and says so.
    assert [field.get("saved") for field in args["fields"]] == [None, True]
    records: list[ApprovalRecord] = await served.runtime.store.list_approvals(None, 50)
    old: list[ApprovalRecord] = [record for record in records if record.decided_by == "replaced"]
    assert len(old) == 1 and old[0].id != card["id"] and old[0].status == "expired", records
    answers = {"answers": [{"name": "USERNAME", "value": USERNAME}, {"name": "PASSWORD", "value": PASSWORD}]}
    late = await served.client.post(f"/api/approvals/{old[0].id}/secret", json=answers)
    assert late.status_code == 422, late.text
    given = await served.client.post(f"/api/approvals/{card['id']}/secret", json=answers)
    assert given.status_code == 200, given.text
    second: str = await _run_after(served.runtime, thread_id, first)
    async with asyncio.timeout(_WAIT_S):
        assert (await served.manager.wait(second)).status == "done"
    (filled,) = await _results(served.runtime, second, "browser_fill_login")
    assert filled.data["ok"] and filled.data["decision"]["source"] == "card", filled.data
    assert not [record for record in await served.runtime.store.list_approvals(None, 50) if record.severity == "high"]
    # A client that asks to keep where a card offered no keeping is told so, and nothing is held.
    plain: ApprovalRecord = await served.runtime.approvals.leave(
        first,
        "ask_secret",
        "A token",
        "secret",
        {"name": "DEMO_TOKEN", "label": "A token", "fields": [{"name": "DEMO_TOKEN", "label": "A", "kind": "secret"}]},
    )
    kept = await served.client.post(f"/api/approvals/{plain.id}/secret", json={"value": PASSWORD, "keep": True})
    assert kept.status_code == 422 and "offers no keeping" in kept.text, kept.text
    assert held_secrets(thread_id) == []


async def test_a_login_there_already_opens_no_card_and_a_chats_values_go_with_it(
    served: _Served, port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    site: str = f"http://127.0.0.1:{port}"
    monkeypatch.setattr(browser_tools, "kept_token", lambda: "a-made-up-service-token")
    served.onepassword.offered = (Login(id="op_made_up", vault_id="v", title="The shop", websites=(site,)),)
    saved: VaultRecord = await served.runtime.vault_items.create(
        LoginDraft(kind="login", website=site, username="somebody", password=SecretStr(OLD_PASSWORD))
    )
    model: _Reader = _Reader(
        [
            _turn("browser_open", url=f"{site}/signin"),
            _ASK,
            _turn("ask_secret", name="DEMO_KEY", label="A key\nDot types this into the site only", why="To test."),
            # A saved login's username goes where it always did: the refusal of a card's field is a card's login's.
            _turn("browser_fill_login", login=saved.id, username="ref:Card"),
            _turn("browser_snapshot"),
            _finish(True),
        ]
    )
    await served.runtime.router.register(_PROVIDER, model)
    started = await served.client.post("/api/runs", json={"goal": "Read my orders", "approvals": "yolo"})
    run_id: str = started.json()["id"]
    thread_id: str = started.json()["thread_id"]
    async with asyncio.timeout(_WAIT_S):
        assert (await served.manager.wait(run_id)).status == "done"
    asked, _ = await _results(served.runtime, run_id, "ask_secret")
    assert "No card was opened" in str(asked.data["text"]) and "op_made_up" in str(asked.data["text"]), asked.data
    plain: dict[str, object] = await _card(served.client, "left", "secret")
    assert plain["summary"] == "A key Dot types this into the site only", plain
    args = plain["args"]
    assert isinstance(args, dict) and args["fields"][0]["label"] == args["label"] == plain["summary"], args
    (filled,) = await _results(served.runtime, run_id, "browser_fill_login")
    assert filled.data["ok"], filled.data
    file: Path = served.home / "held-secrets" / f"{thread_id}.json"
    now: float = time.time()
    save_sign_in(thread_id, site, USERNAME, PASSWORD, 512, run_id, now, now)
    await maintain_store(served.runtime.store, served.runtime.memory, now + HOLD_S - 60.0)
    assert await asyncio.to_thread(file.exists)
    await maintain_store(served.runtime.store, served.runtime.memory, now + HOLD_S + 60.0)
    assert not await asyncio.to_thread(file.exists), "what no longer holds leaves the disk without a restart"
    save_sign_in(thread_id, site, USERNAME, PASSWORD, 512, run_id, now, now)
    await served.runtime.store.delete_threads([thread_id])
    assert not await asyncio.to_thread(file.exists), "a chat's values go with it"


async def test_only_a_run_that_takes_the_cards_answer_gets_its_unasked_fill(served: _Served) -> None:
    site: str = "https://shop.example"
    thread: ThreadRecord = await served.runtime.store.create_thread("Orders", "test")
    asked, other, follow = [
        await served.runtime.store.create_run(
            thread.id, goal, "task", "ollama:none", None, "test", "medium", "standard", None, "ask", False, None, None
        )
        for goal in ("Read my orders", "Something else", "Read my orders\n\nand what came after")
    ]
    now: float = time.time()
    save_sign_in(thread.id, site, USERNAME, PASSWORD, 512, asked.id, now, now)
    card: ApprovalRecord = await served.runtime.approvals.leave(
        asked.id,
        "ask_secret",
        "Sign in to shop.example",
        "secret",
        {
            "sign_in": {"website": site, "username": ""},
            "fields": [{"name": "PASSWORD", "label": "P", "kind": "secret"}],
        },
    )
    handle = SimpleNamespace(run_id=other.id, inbox=asyncio.Queue())
    # Another task at work in the chat is told, and its fill asks.
    await served.manager._hand_secret(handle, card, "ui")
    assert handle.inbox.qsize() == 1
    assert [one.runs for one in held_sign_ins(thread.id, now)] == [(asked.id,)]
    handle.run_id = follow.id
    await served.manager._hand_secret(handle, card, "ui")
    assert [one.runs for one in held_sign_ins(thread.id, now)] == [(asked.id, follow.id)]


async def test_keeping_replaces_no_login_saved_after_the_card_was_asked(served: _Served, port: int) -> None:
    site: str = f"http://127.0.0.1:{port}"
    model: _Reader = _Reader(
        [
            _turn("browser_open", url=f"{site}/signin"),
            _turn("ask_secret", label="The login", why="Orders.", sign_in=True, username=USERNAME),
            _finish(False),
            _finish(False),
        ]
    )
    await served.runtime.router.register(_PROVIDER, model)
    started = await served.client.post("/api/runs", json={"goal": "Read my orders", "approvals": "yolo"})
    first: str = started.json()["id"]
    thread_id: str = started.json()["thread_id"]
    async with asyncio.timeout(_WAIT_S):
        await served.manager.wait(first)
    card: dict[str, object] = await _card(served.client, "left", "secret")
    args = card["args"]
    assert isinstance(args, dict)
    assert [field.get("saved") for field in args["fields"]] == [None]
    since: VaultRecord = await served.runtime.vault_items.create(
        LoginDraft(kind="login", website=site, username=USERNAME, password=SecretStr(OLD_PASSWORD))
    )
    given = await served.client.post(f"/api/approvals/{card['id']}/secret", json={"value": PASSWORD, "keep": True})
    assert given.status_code == 200, given.text
    assert given.json()["not_kept"] == [{"name": "PASSWORD", "reason": "vault"}], given.text
    assert served.keychain.kept == {since.id: {"password": OLD_PASSWORD}}
    second: str = await _run_after(served.runtime, thread_id, first)
    async with asyncio.timeout(_WAIT_S):
        await served.manager.wait(second)
