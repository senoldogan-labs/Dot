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

from dotagent import secrets
from dotagent.agent.manager import BACKGROUND_SOURCE, RunManager
from dotagent.config import load_config
from dotagent.core.paths import ensure_layout
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.server import VOICE_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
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

# The end of a run that can do nothing more without its card (item 4040).
_STUCK: ScriptedTurn = ScriptedTurn(
    text="",
    calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "The visits wait on the card.", "success": False}),),
)


def _held_open(flag: Path) -> ScriptedTurn:
    """Other work of the run, which lasts until ``flag`` is there."""
    command: str = f"while [ ! -f {flag} ]; do sleep 0.05; done"
    return ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": command}),))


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
    # A test that reads the folder takes its run's turns from its parameter; the others, the second run's card.
    param: str = getattr(request, "param", "")
    # A card nobody answers in time (item 4040): the run waits for it half a second.
    waits_s: float | None = {"late": 0.5, "refused": 2.0}.get(param)
    policy: str = "" if waits_s is None else f"[policy]\napproval_timeout_s = {waits_s}\n\n"
    (home / "config.toml").write_text(
        f"{policy}[browser]\nheadless = true\n\n[agent]\ngoal_mode = false\n\n"
        f'[models]\nmain = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false',
        encoding="utf-8",
    )
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    second: list[ScriptedTurn] = _reads_of_the_folder(home) if param == "reads" else [_ASK]
    # The card of several fields (item 2040) is the first run's, in its own test.
    first: list[ScriptedTurn] = [_ASK_FIELDS, _USE_FIELDS, _FINISH] if param == "fields" else [_ASK, _USE, _FINISH]
    turns: list[ScriptedTurn] = [*first, *second, _FINISH]
    # Item 4040: a run that ends on its card, and one that is still at other work as the card is saved.
    if param in ("left", "late", "refused"):
        turns = [_ASK, _STUCK, _USE, _FINISH]
    if param == "marks":
        turns = [_ASK, _STUCK, _held_open(tmp_path / "looked"), _STUCK, _held_open(tmp_path / "resumed"), _FINISH]
    if param == "carried":
        turns = [_FINISH, _ASK, _STUCK, _FINISH, _held_open(tmp_path / "looked"), _FINISH]
    if param == "at_work":
        turns = [_ASK, _held_open(tmp_path / "saved"), _USE, _FINISH]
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
        # Dot's own line first, which the run neither writes nor takes away (item 4378).
        "why": "What you type here can be read by this chat's commands and is tied to no website.\n\n"
        "To read the visits. Make one at demo.example: Profile, then Tokens, then Create, read only.",
        "dots_line": "What you type here can be read by this chat's commands and is tied to no website.",
        "fields": [
            {
                "name": "DEMO_TOKEN",
                "label": "Demo API token (read)",
                "kind": "secret",
                "min_chars": 4,
                "max_chars": 8192,
            }
        ],
        "keep_max_chars": 2238,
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


async def _left_card(client: httpx.AsyncClient) -> dict[str, object]:
    async with asyncio.timeout(_WAIT_S):
        while True:
            found = (await client.get("/api/approvals", params={"status": "left", "limit": 10})).json()
            if found:
                return found[0]
            await asyncio.sleep(0.05)


@pytest.mark.parametrize(("served", "approvals"), [("left", "yolo"), ("late", "ask")], indirect=["served"])
async def test_saving_on_a_card_a_run_left_goes_on_with_the_work(
    served: tuple[RunManager, httpx.AsyncClient], approvals: str
) -> None:
    """Item 4040: the card of a run that ended on it, in yolo and in a mode that asks where nobody answered in time,
    is answered later, and the work goes on in a new run whose command reads the secret. The words that tell it are
    Dot's, never the owner's, and hold no value."""
    manager, client = served
    store = manager._runtime.store
    started = await client.post("/api/runs", json={"goal": "Read the visits of my site", "approvals": approvals})
    assert started.status_code == 201, started.text
    run_id, thread_id = started.json()["id"], started.json()["thread_id"]
    async with asyncio.timeout(_WAIT_S):
        asked = await manager.wait(run_id)
    assert asked.end_reason == "owner_wait", asked
    card: dict[str, object] = await _left_card(client)
    assert card["tool"] == "ask_secret"
    given = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": VALUE})
    assert given.status_code == 200, given.text
    assert (given.json()["status"], given.json()["note"]) == ("approved", "")
    (newest,) = await store.list_runs(1, thread_id)
    assert newest.id != run_id
    async with asyncio.timeout(_WAIT_S):
        went_on = await manager.wait(newest.id)
    assert went_on.status == "done", went_on
    assert (went_on.goal, went_on.owner_words) == (asked.goal, asked.owner_words)
    # Item 4044: the record says the goal is the earlier run's, so the phone does not draw it a second time.
    assert (asked.goes_on, went_on.goes_on) == (False, True)
    events: list[EventRecord] = await store.list_events(newest.id, 0, 500)
    (queued,) = [event.data for event in events if event.kind == "run_queued"]
    assert queued["goes_on"] is True
    (used,) = [str(event.data.get("text", "")) for event in events if event.kind == "tool_result"][:1]
    assert str(len(VALUE)) in used and VALUE not in used, used
    said: str = json.dumps([message.content for message in await store.load_messages(thread_id, 0)])
    assert "The user saved $DEMO_TOKEN on the card" in said
    assert VALUE not in said and VALUE not in went_on.model_dump_json()
    for event in [*await store.list_events(run_id, 0, 500), *events]:
        assert VALUE not in json.dumps(event.data), event.kind


@pytest.mark.parametrize("served", ["at_work"], indirect=True)
async def test_saving_while_the_run_is_at_other_work_tells_it_in_dots_words(
    served: tuple[RunManager, httpx.AsyncClient], tmp_path: Path
) -> None:
    """Item 4040: the run that left the card is still at work: it is told in the same run, and no other starts."""
    manager, client = served
    store = manager._runtime.store
    started = await client.post("/api/runs", json={"goal": "Read the visits of my site", "approvals": "yolo"})
    run_id, thread_id = started.json()["id"], started.json()["thread_id"]
    card: dict[str, object] = await _left_card(client)
    given = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": VALUE})
    assert given.status_code == 200, given.text
    await asyncio.to_thread((tmp_path / "saved").touch)
    async with asyncio.timeout(_WAIT_S):
        assert (await manager.wait(run_id)).status == "done"
    assert [run.id for run in await store.list_runs(5, thread_id)] == [run_id]
    events: list[EventRecord] = await store.list_events(run_id, 0, 500)
    (note,) = [event.data for event in events if event.kind == "steer"]
    assert str(note["text"]).startswith("[Dot] The user saved $DEMO_TOKEN on the card")
    assert (note["vouches"], note["question_id"]) == (False, card["id"])
    for event in events:
        assert VALUE not in json.dumps(event.data), event.kind


@pytest.mark.parametrize("served", ["marks"], indirect=True)
@pytest.mark.parametrize("source", [SCHEDULE_SOURCE, VOICE_SOURCE])
async def test_the_run_a_saved_secret_starts_keeps_the_marks_of_the_one_that_asked(
    served: tuple[RunManager, httpx.AsyncClient], source: str, tmp_path: Path
) -> None:
    """Item 4040: the press gives a value and no word on the work, so the work of a schedule keeps its sandbox and the
    work asked for by voice still waits for the owner's tap, also in the run that resumes the one the press started."""
    manager, client = served
    store = manager._runtime.store
    chat = await store.create_thread("Morning check", source)
    asked = await manager.start(
        "Read the visits", "task", SCRIPTED_MODEL, chat.id, source, None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(asked.id)
    card: dict[str, object] = await _left_card(client)
    given = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": VALUE})
    assert given.status_code == 200, given.text
    (newest,) = await store.list_runs(1, chat.id)
    assert newest.id != asked.id
    marks: tuple[bool, bool] = (source == SCHEDULE_SOURCE, source == VOICE_SOURCE)
    gate = manager._handle(newest.id).gate
    assert (gate.unattended, gate.spoken) == marks
    await asyncio.to_thread((tmp_path / "looked").touch)
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(newest.id)
    again = await manager.resume(newest.id)
    gate = manager._handle(again.id).gate
    assert (gate.unattended, gate.spoken) == marks
    await asyncio.to_thread((tmp_path / "resumed").touch)
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(again.id)


@pytest.mark.parametrize("served", ["carried"], indirect=True)
async def test_a_carried_schedule_run_keeps_its_sandbox_after_a_newer_typed_run(
    served: tuple[RunManager, httpx.AsyncClient], tmp_path: Path
) -> None:
    """Item 4040: a carried run in the owner's chat after a /loop firing keeps UNATTENDED_EVENT at start, so a newer
    typed run before the owner saves its secret card cannot drop the sandbox."""
    manager, client = served
    store = manager._runtime.store
    chat = await store.create_thread("Owners chat", "ui")
    firing = await manager.start(
        "Check the build",
        "task",
        SCRIPTED_MODEL,
        chat.id,
        SCHEDULE_SOURCE,
        None,
        None,
        "standard",
        None,
        "yolo",
        False,
        (),
    )
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(firing.id)
    carried = await manager.start(
        "Command ended",
        "task",
        SCRIPTED_MODEL,
        chat.id,
        BACKGROUND_SOURCE,
        None,
        None,
        "standard",
        None,
        "yolo",
        False,
        (),
    )
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(carried.id)
    card: dict[str, object] = await _left_card(client)
    typed = await manager.start(
        "What else is on today", "task", SCRIPTED_MODEL, chat.id, "ui", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(typed.id)
    given = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": VALUE})
    assert given.status_code == 200, given.text
    (newest,) = await store.list_runs(1, chat.id)
    assert newest.id not in {firing.id, carried.id, typed.id}
    assert manager._handle(newest.id).gate.unattended is True
    await asyncio.to_thread((tmp_path / "looked").touch)
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(newest.id)


@pytest.mark.parametrize("served", ["refused"], indirect=True)
async def test_a_card_that_ran_out_of_time_tells_the_run_why_it_refused_a_value(
    served: tuple[RunManager, httpx.AsyncClient],
) -> None:
    manager, client = served
    started = await client.post("/api/runs", json={"goal": "Read the visits of my site", "approvals": "ask"})
    card = await _card(client)
    bad = await client.post(f"/api/approvals/{card['id']}/secret", json={"value": "abc"})
    assert bad.status_code == 422, bad.text
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(started.json()["id"])
    events = await manager._runtime.store.list_events(started.json()["id"], 0, 500)
    (said, *_) = [str(event.data.get("text", "")) for event in events if event.kind == "tool_result"]
    assert "not saved yet" in said and "at least 4" in said, said


@pytest.mark.parametrize("served", ["left"], indirect=True)
async def test_a_short_code_sent_in_words_from_a_left_card_goes_on_with_the_work(
    served: tuple[RunManager, httpx.AsyncClient],
) -> None:
    """Items 1073 and 4040: the card a run left declines with a code as its note; the work goes on with the code as
    the owner's answer, and nothing says that a secret was saved."""
    manager, client = served
    store = manager._runtime.store
    started = await client.post("/api/runs", json={"goal": "Sign in with the code", "approvals": "yolo"})
    run_id, thread_id = started.json()["id"], started.json()["thread_id"]
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(run_id)
    card: dict[str, object] = await _left_card(client)
    sent = await client.post(f"/api/approvals/{card['id']}/decision", json={"approve": False, "note": "817"})
    assert sent.status_code == 200, sent.text
    assert (sent.json()["status"], sent.json()["note"]) == ("denied", "817")
    (newest,) = await store.list_runs(1, thread_id)
    assert newest.id != run_id and newest.goal.endswith("817")
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(newest.id)
    said: str = json.dumps([message.content for message in await store.load_messages(thread_id, 0)])
    assert "The user saved" not in said
