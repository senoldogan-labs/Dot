"""A run asks for a secret on a card of its own (item 857): the owner gives it through the card's route, the chat's
next command reads it from its environment, and the value is in no event, approval, message, tool result, log or
file of the home but the chat's own. The plain decision of the card refuses a yes with no value; a decline tells the
run so. A real server on a scripted model; the value is made up and the command only counts and prints it."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import async_playwright, expect

from dotagent import secrets
from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.paths import ensure_layout
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import ApprovalRecord, EventRecord
from dotagent.tools.meta import FINISH_TOOL

pytestmark = pytest.mark.asyncio

TOKEN: str = "ask-secret-token"
VALUE: str = "made-up-cloud-token-0123456789-item-857"
SHORT: str = "Q7m2Xp"  # made up; six characters
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 30.0
_ASK: ScriptedTurn = ScriptedTurn(
    text="",
    calls=(
        ScriptedCall(
            tool="ask_secret",
            arguments={
                "name": "DEMO_TOKEN",
                "label": "Demo API token (read)",
                "why": "To read the visits. Make one at demo.example: Profile, then Tokens, then Create, read only.",
            },
        ),
    ),
)
# The command counts the value's characters and prints it: the count shows it reached the command, the print that what
# a command prints of it is masked.
_USE: ScriptedTurn = ScriptedTurn(
    text="",
    calls=(ScriptedCall(tool="shell", arguments={"command": 'printf %s "$DEMO_TOKEN" | wc -c; echo "$DEMO_TOKEN"'}),),
)
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)
)


# Item 2040: an App Store Connect key on one card: the issuer's id (shown as typed), the key's id and its .p8 file.
_ISSUER: str = "69a6de70-made-up-issuer-item-2040"
_KEY_ID: str = "MADEUPKEY2040"
_P8: str = (
    "-----BEGIN PRIVATE KEY-----\n"
    "MIGTAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBHkwdwIBAQQgmadeUpKeyItem2040\n"
    "-----END PRIVATE KEY-----"
)
_ASK_FIELDS: ScriptedTurn = ScriptedTurn(
    text="",
    calls=(
        ScriptedCall(
            tool="ask_secret",
            arguments={
                "label": "App Store Connect API key",
                "why": "To upload the build. Users and Access, then Integrations, then App Store Connect API.",
                "fields": [
                    {"name": "ASC_ISSUER_ID", "label": "Issuer ID", "kind": "text"},
                    {"name": "ASC_KEY_ID", "label": "Key ID", "kind": "secret"},
                    {"name": "ASC_KEY", "label": "Key file (.p8)", "kind": "file"},
                ],
            },
        ),
    ),
)
_USE_FIELDS: ScriptedTurn = ScriptedTurn(
    text="",
    calls=(
        ScriptedCall(
            tool="shell",
            arguments={
                "command": 'printf %s "$ASC_ISSUER_ID" | wc -c; printf %s "$ASC_KEY_ID" | wc -c; '
                'printf %s "$ASC_KEY" | wc -l; echo "$ASC_KEY"; printf %s "$ASC_KEY" | sed -n 1p; '
                'printf %s "$ASC_KEY" | sed -n 2p'
            },
        ),
    ),
)


def _reads_of_the_folder(home: Path) -> list[ScriptedTurn]:
    """Runs of another chat that try to read the chats' secrets from their folder: one, a command then a file tool;
    the next, in yolo, a command."""
    folder: Path = home / "held-secrets"
    read: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool="shell", arguments={"command": f"cat {folder}/*.json"}),)
    )
    return [
        read,
        ScriptedTurn(text="", calls=(ScriptedCall(tool="list_dir", arguments={"path": str(folder)}),)),
        _FINISH,
        read,
    ]


@pytest_asyncio.fixture
async def served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> AsyncIterator[tuple[RunManager, httpx.AsyncClient]]:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]\ngoal_mode = false\n\n"
        f'[models]\nmain = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false',
        encoding="utf-8",
    )
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    # A test that reads the folder takes its run's turns from its parameter; the others, the second run's card.
    param: str = getattr(request, "param", "")
    second: list[ScriptedTurn] = _reads_of_the_folder(home) if param == "reads" else [_ASK]
    # The card of several fields (item 2040) is the first run's, in its own test.
    first: list[ScriptedTurn] = [_ASK_FIELDS, _USE_FIELDS, _FINISH] if param == "fields" else [_ASK, _USE, _FINISH]
    await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [*first, *second, _FINISH]))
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
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_WAIT_S
        ) as client:
            yield manager, client
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()
        await close_runtime(runtime)


async def _card(client: httpx.AsyncClient) -> dict[str, object]:
    async with asyncio.timeout(_WAIT_S):
        while True:
            found = (await client.get("/api/approvals", params={"status": "pending", "limit": 10})).json()
            if found:
                return found[0]
            await asyncio.sleep(0.05)


async def test_the_secret_reaches_the_chats_command_and_nothing_else(
    served: tuple[RunManager, httpx.AsyncClient], tmp_path: Path
) -> None:
    manager, client = served
    started = await client.post("/api/runs", json={"goal": "Read the visits of my site", "approvals": "ask"})
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    card: dict[str, object] = await _card(client)
    assert card["severity"] == "secret" and card["tool"] == "ask_secret"
    assert card["args"] == {
        "name": "DEMO_TOKEN",
        "label": "Demo API token (read)",
        "why": "To read the visits. Make one at demo.example: Profile, then Tokens, then Create, read only.",
        "fields": [
            {
                "name": "DEMO_TOKEN",
                "label": "Demo API token (read)",
                "kind": "secret",
                "min_chars": 4,
                "max_chars": 8192,
            }
        ],
    }
    # A yes with no value is refused: it would tell the run a secret was given.
    plain = await client.post(f"/api/approvals/{card['id']}/decision", json={"approve": True, "note": VALUE})
    assert plain.status_code == 422, plain.text
    given = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": VALUE})
    assert given.status_code == 200, given.text
    assert (given.json()["status"], given.json()["note"]) == ("approved", "")
    # Once given, the card takes nothing more.
    again = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": VALUE})
    assert again.status_code == 422, again.text
    async with asyncio.timeout(_WAIT_S):
        assert (await manager.wait(run_id)).status == "done"
    events: list[EventRecord] = await manager._runtime.store.list_events(run_id, 0, 500)
    results: dict[str, str] = {
        str(event.data.get("tool")): str(event.data.get("text", "")) for event in events if event.kind == "tool_result"
    }
    asked, used = results["ask_secret"], results["shell"]
    # The run reads the name to use, never the value; its command read the value, and printed it masked.
    assert "$DEMO_TOKEN" in asked
    assert str(len(VALUE)) in used
    for event in events:
        assert VALUE not in json.dumps(event.data), event.kind
    approvals: list[ApprovalRecord] = await manager._runtime.store.list_approvals(None, 50)
    assert all(VALUE not in record.model_dump_json() for record in approvals)
    # No file of the home but the chat's own holds it, the database and the logs among them.
    home: Path = tmp_path / "home"
    held: Path = home / "held-secrets" / f"{started.json()['thread_id']}.json"
    holding: list[Path] = await asyncio.to_thread(_files_holding, [home, tmp_path / "logs"], VALUE)
    assert holding == [held], holding


def _files_holding(folders: list[Path], value: str) -> list[Path]:
    return [
        file
        for folder in folders
        for file in sorted(folder.rglob("*"))
        if file.is_file() and value.encode() in file.read_bytes()
    ]


@pytest.mark.parametrize("served", ["fields"], indirect=True)
async def test_a_card_of_several_fields_holds_them_all_and_a_key_files_text_is_masked(
    served: tuple[RunManager, httpx.AsyncClient], tmp_path: Path
) -> None:
    manager, client = served
    started = await client.post("/api/runs", json={"goal": "Upload the build to TestFlight", "approvals": "ask"})
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    card: dict[str, object] = await _card(client)
    args = card["args"]
    assert isinstance(args, dict) and "name" not in args, "an older client cannot answer part of a card of several"
    assert [(field["name"], field["kind"]) for field in args["fields"]] == [
        ("ASC_ISSUER_ID", "text"),
        ("ASC_KEY_ID", "secret"),
        ("ASC_KEY", "file"),
    ]
    # An older phone's one value is refused with a word to update; a field left out is refused; nothing is held.
    old = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": _KEY_ID})
    assert old.status_code == 422 and "update the app" in old.text, old.text
    part = await client.post(
        f"/api/approvals/{card['id']}/secret", json={"answers": [{"name": "ASC_KEY_ID", "value": _KEY_ID}]}
    )
    assert part.status_code == 422, part.text
    answers = [
        {"name": "ASC_ISSUER_ID", "value": _ISSUER},
        {"name": "ASC_KEY_ID", "value": _KEY_ID},
        {"name": "ASC_KEY", "value": _P8},
    ]
    given = await client.post(f"/api/approvals/{card['id']}/secret", json={"answers": answers})
    assert given.status_code == 200, given.text
    async with asyncio.timeout(_WAIT_S):
        assert (await manager.wait(run_id)).status == "done"
    events: list[EventRecord] = await manager._runtime.store.list_events(run_id, 0, 500)
    results: dict[str, str] = {
        str(event.data.get("tool")): str(event.data.get("text", "")) for event in events if event.kind == "tool_result"
    }
    asked, used = results["ask_secret"], results["shell"]
    assert "$ASC_ISSUER_ID" in asked and "$ASC_KEY (the file's text)" in asked, asked
    # The command read every one (the key's three lines). The key printed whole is masked whole, and a line of it
    # printed alone is masked too (Dot's own mask of a private key's block takes its first line with it).
    assert str(len(_ISSUER)) in used and str(len(_KEY_ID)) in used, used
    assert "MADEUPKEY2040" not in used and "madeUpKeyItem2040" not in used, used
    assert used.count("***") >= 2, used
    for value in (_ISSUER, _KEY_ID, "MIGTAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBHkwdwIBAQQgmadeUpKeyItem2040"):
        for event in events:
            assert value not in json.dumps(event.data), event.kind
        holding: list[Path] = await asyncio.to_thread(_files_holding, [tmp_path / "home", tmp_path / "logs"], value)
        assert [file.name for file in holding] == [f"{started.json()['thread_id']}.json"], holding


async def test_a_declined_card_tells_the_run_so(served: tuple[RunManager, httpx.AsyncClient]) -> None:
    manager, client = served
    # The script's first run is the test above's: start one and give it what it asks, so this one is the second.
    first = await client.post("/api/runs", json={"goal": "Read the visits", "approvals": "ask"})
    card = await _card(client)
    await client.post(f"/api/approvals/{card['id']}/secret", json={"value": VALUE})
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(first.json()["id"])
    second = await client.post("/api/runs", json={"goal": "Read the visits again", "approvals": "ask"})
    card = await _card(client)
    declined = await client.post(f"/api/approvals/{card['id']}/decision", json={"approve": False, "note": ""})
    assert declined.status_code == 200, declined.text
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(second.json()["id"])
    events = await manager._runtime.store.list_events(second.json()["id"], 0, 200)
    (said,) = [
        str(event.data.get("text", ""))
        for event in events
        if event.kind == "tool_result" and event.data.get("tool") == "ask_secret"
    ]
    assert "did not give" in said and "Do not ask for it in a message" in said


async def test_a_short_code_sent_as_a_message_reaches_the_run_in_the_owners_words(
    served: tuple[RunManager, httpx.AsyncClient],
) -> None:
    """Item 1073: a code shorter than a card holds (the owner's 4-digit code) goes as a message instead: the card is
    declined with the code as its note, and the run is told it in the owner's words, to use as it is."""
    manager, client = served
    first = await client.post("/api/runs", json={"goal": "Read the visits", "approvals": "ask"})
    card = await _card(client)
    await client.post(f"/api/approvals/{card['id']}/secret", json={"value": VALUE})
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(first.json()["id"])
    second = await client.post("/api/runs", json={"goal": "Sign in with the code", "approvals": "ask"})
    card = await _card(client)
    # The card refuses a value too short to mask, as the page says before it is sent.
    refused = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": "817"})
    assert refused.status_code == 422, refused.text
    sent = await client.post(f"/api/approvals/{card['id']}/decision", json={"approve": False, "note": "817"})
    assert sent.status_code == 200, sent.text
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(second.json()["id"])
    events = await manager._runtime.store.list_events(second.json()["id"], 0, 200)
    (said,) = [
        str(event.data.get("text", ""))
        for event in events
        if event.kind == "tool_result" and event.data.get("tool") == "ask_secret"
    ]
    assert "wrote instead: 817" in said and "use it as it is" in said


@pytest.mark.parametrize("served", ["reads"], indirect=True)
async def test_a_run_of_another_chat_cannot_read_the_folder_the_secrets_are_held_in(
    served: tuple[RunManager, httpx.AsyncClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    manager, client = served
    # Pasted with a line end, as a value copied from a page often is: it is held, and masked, without it.
    first = await client.post("/api/runs", json={"goal": "Read the visits", "approvals": "ask"})
    card = await _card(client)
    given = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": f"  {VALUE}\n"})
    assert given.status_code == 200, given.text
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(first.json()["id"])
    first_events = await manager._runtime.store.list_events(first.json()["id"], 0, 200)
    (used,) = [
        str(event.data.get("text", ""))
        for event in first_events
        if event.kind == "tool_result" and event.data.get("tool") == "shell"
    ]
    assert str(len(VALUE)) in used and VALUE not in used
    other = await client.post("/api/runs", json={"goal": "Look around", "approvals": "ask"})
    assert other.json()["thread_id"] != first.json()["thread_id"]
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(other.json()["id"])
    events = await manager._runtime.store.list_events(other.json()["id"], 0, 200)
    results: dict[str, EventRecord] = {
        str(event.data.get("tool")): event for event in events if event.kind == "tool_result"
    }
    # Refused before it ran: the folder is guarded as the secrets file is.
    for tool in ("shell", "list_dir"):
        assert results[tool].data.get("ok") is False, results[tool].data
        assert "DEMO_TOKEN" not in str(results[tool].data.get("text", ""))
    # A yolo run may read any file, this one too: what it reads of the value is masked, in its history as well, in a
    # process whose masks lack it (a `dotx run` started before the value was given on the daemon's page).
    monkeypatch.setattr(secrets, "_filled", frozenset())
    loose = await client.post("/api/runs", json={"goal": "Look around again", "approvals": "yolo"})
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(loose.json()["id"])
    loose_events = await manager._runtime.store.list_events(loose.json()["id"], 0, 200)
    (read,) = [str(event.data.get("text", "")) for event in loose_events if event.kind == "tool_result"][:1]
    assert "DEMO_TOKEN" in read and "***" in read
    for event in [*events, *loose_events]:
        assert VALUE not in json.dumps(event.data), event.kind
    for run in (other, loose):
        history = await manager._runtime.store.load_messages(run.json()["thread_id"], 0)
        assert all(VALUE not in message.model_dump_json() for message in history)


@pytest.mark.browser
async def test_the_card_takes_the_secret_in_a_box_that_shows_no_letter_and_says_where_it_goes(
    served: tuple[RunManager, httpx.AsyncClient], tmp_path: Path
) -> None:
    manager, client = served
    started = await client.post("/api/runs", json={"goal": "Read the visits of my site", "approvals": "ask"})
    run_id: str = started.json()["id"]
    await _card(client)
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
            await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            await page.goto(ui_url("127.0.0.1", port, TOKEN))
            await page.goto(f"http://127.0.0.1:{port}/#/runs/{run_id}")
            card = page.locator(".approval.secret")
            await expect(card).to_be_visible()
            await expect(card.locator(".secret-label")).to_have_text("Demo API token (read)")
            await expect(card.locator(".secret-why")).to_contain_text("Make one at demo.example")
            box = card.get_by_role("textbox", name="Demo API token (read)")
            await expect(box).to_have_attribute("type", "password")
            await expect(card.locator(".secret-foot")).to_contain_text("Kept out of the chat")
            await expect(card.get_by_role("button", name="Decline")).to_be_visible()
            await page.screenshot(path=str(tmp_path / "secret-card.png"))
            # Too short to mask (item 1073): Save waits, and the card says why and offers to send it as a message.
            await expect(card.get_by_role("button", name="Save securely")).to_be_disabled()
            await box.fill("817")
            await expect(card.get_by_role("button", name="Save securely")).to_be_disabled()
            await expect(card.locator(".secret-short")).to_contain_text("at least 4 characters")
            await expect(card.get_by_role("button", name="Send as a message")).to_be_visible()
            await page.screenshot(path=str(tmp_path / "secret-short.png"))
            await box.fill(VALUE)
            await expect(card.locator(".secret-short")).to_be_hidden()
            await card.get_by_role("button", name="Save securely").click()
            # Answered, the card leaves the conversation, its box emptied, and the run goes on.
            await expect(page.locator(".approval.secret")).to_have_count(0)
            async with asyncio.timeout(_WAIT_S):
                assert (await manager.wait(run_id)).status == "done"
            # The page never shows the value, the command's output masked included.
            assert VALUE not in await page.content()
        finally:
            await browser.close()


@pytest.mark.browser
@pytest.mark.parametrize("served", ["fields"], indirect=True)
@pytest.mark.parametrize("viewport", [(1440, 900), (390, 844)], ids=["desktop", "phone"])
async def test_a_card_of_several_fields_takes_each_in_its_own_box_and_a_key_file_picked_here(
    served: tuple[RunManager, httpx.AsyncClient], tmp_path: Path, viewport: tuple[int, int]
) -> None:
    """Item 2040 on the web: each field's words and the name its commands read it as; the Key ID in a box that shows no
    letter, the Issuer ID in one that shows them, the key file picked here; Save securely once every field holds one."""
    manager, client = served
    started = await client.post("/api/runs", json={"goal": "Upload the build to TestFlight", "approvals": "ask"})
    run_id: str = started.json()["id"]
    await _card(client)
    port: int | None = client.base_url.port
    assert port is not None
    key_file: Path = tmp_path / "AuthKey_MADEUPKEY2040.p8"
    await asyncio.to_thread(key_file.write_text, _P8, "utf-8")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            width, height = viewport
            page = await browser.new_page(viewport={"width": width, "height": height}, reduced_motion="reduce")
            await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            await page.goto(ui_url("127.0.0.1", port, TOKEN))
            await page.goto(f"http://127.0.0.1:{port}/#/runs/{run_id}")
            card = page.locator(".approval.secret-fields")
            await expect(card).to_be_visible()
            await expect(card.locator(".secret-field-name")).to_have_text(["$ASC_ISSUER_ID", "$ASC_KEY_ID", "$ASC_KEY"])
            # Every box shows no letter at first, the id's too, which Show reveals (the security review of item 2040).
            issuer = card.get_by_label("Issuer ID")
            await expect(issuer).to_have_attribute("type", "password")
            await card.get_by_role("button", name="Show").click()
            await expect(issuer).to_have_attribute("type", "text")
            await expect(card.get_by_label("Key ID")).to_have_attribute("type", "password")
            save = card.get_by_role("button", name="Save securely")
            await expect(save).to_be_disabled()
            await issuer.fill(_ISSUER)
            await card.get_by_label("Key ID").fill(_KEY_ID)
            # The key file is still to pick.
            await expect(save).to_be_disabled()
            await card.get_by_label("Key file (.p8)").set_input_files(str(key_file))
            await expect(card.locator(".secret-file-said")).to_contain_text("AuthKey_MADEUPKEY2040.p8")
            await expect(save).to_be_enabled()
            box = await card.bounding_box()
            assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= width, box
            await page.screenshot(path=str(tmp_path / f"secret-fields-{width}.png"))
            await save.click()
            await expect(page.locator(".approval.secret-fields")).to_have_count(0)
            async with asyncio.timeout(_WAIT_S):
                assert (await manager.wait(run_id)).status == "done"
            content: str = await page.content()
            assert _ISSUER not in content and _KEY_ID not in content and "madeUpKeyItem2040" not in content
        finally:
            await browser.close()


async def test_a_short_secret_is_masked_and_a_refused_value_can_be_filled_again(
    served: tuple[RunManager, httpx.AsyncClient], tmp_path: Path
) -> None:
    manager, client = served
    started = await client.post("/api/runs", json={"goal": "Read the visits of my site", "approvals": "ask"})
    run_id, card = started.json()["id"], await _card(client)
    assert card["args"]["fields"][0]["min_chars"] == 4
    bad = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": "abc"})
    error = bad.json()
    assert bad.status_code == 422 and error["context"]["reason"] == "too_short" and "at least 4" in error["message"]
    pending = (await client.get("/api/approvals", params={"status": "pending", "limit": 10})).json()
    assert [record["id"] for record in pending] == [card["id"]]
    given = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": SHORT})
    assert given.status_code == 200
    async with asyncio.timeout(_WAIT_S):
        assert (await manager.wait(run_id)).status == "done"
    events = await manager._runtime.store.list_events(run_id, 0, 500)
    used = next(
        str(e.data.get("text", "")) for e in events if e.kind == "tool_result" and e.data.get("tool") == "shell"
    )
    assert str(len(SHORT)) in used and SHORT not in used and "***" in used, used
    assert all(SHORT not in json.dumps(event.data) for event in events)


async def test_a_refused_card_tells_the_run_the_reason_when_it_is_declined(
    served: tuple[RunManager, httpx.AsyncClient],
) -> None:
    manager, client = served
    started = await client.post("/api/runs", json={"goal": "Read the visits of my site", "approvals": "ask"})
    card = await _card(client)
    bad = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": "abc"})
    assert bad.status_code == 422 and "at least 4" in bad.json()["message"]
    declined = await client.post(f"/api/approvals/{card['id']}/decision", json={"approve": False, "note": ""})
    assert declined.status_code == 200
    async with asyncio.timeout(_WAIT_S):
        assert (await manager.wait(started.json()["id"])).status == "done"
    events = await manager._runtime.store.list_events(started.json()["id"], 0, 500)
    said = " ".join(
        str(e.data.get("text", "")) for e in events if e.kind == "tool_result" and e.data.get("tool") == "ask_secret"
    )
    assert "at least 4" in said, said
