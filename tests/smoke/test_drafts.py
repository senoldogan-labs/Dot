"""A draft a run writes is a card the owner sends, changed or not, or discards (item 314): nothing goes out before Send,
and then Mail or Messages gets what the card holds; a send the application refuses says why and can be sent again; a
second press, here or on another screen, sends nothing; the phone hears of the draft. A stopped daemon sends none again,
and the locks of the drafts decided are let go. A real daemon whose scripted model calls draft_message; ``osascript`` is
a stand-in that writes down what it was given, so that no email or message leaves the Mac."""

import asyncio
import json
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.core.types import JsonObject
from dotagent.desktop import script as osascript
from dotagent.drafts.service import (
    _MAILBOX_LOCKS,
    _MAILBOX_USERS,
    DRAFT_CREATED_EVENT,
    DRAFT_DECIDED_EVENT,
    STOPPED_WHILE_SENDING,
    _writing,
    fail_unsettled_drafts,
)
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.notify.push import PushMessage, push_message
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import DraftRecord, EventRecord, RunRecord, ThreadRecord
from dotagent.tools.drafts import DRAFT_TOOL
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "drafts-test-token"
WAIT_S: float = 30.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
REPORT: str = "Hi Ayşe,\n\nThe weekly report is attached.\n\nDot"
REPORT_NOW: str = "Hi Ayşe,\n\nThe weekly report is attached; the numbers are up.\n\nDot"
LATE: str = "Running 10 minutes late."
LUNCH: str = "Lunch on Friday?"
# Words the stand-in of osascript refuses, as Mail refuses a send when its account is offline.
REFUSED: str = "OFFLINE"
OFFLINE_SAYS: str = "execution error: Mail got an error: the account is offline. (-1728)"
_STAND_IN: str = f"""#!{sys.executable} -I
import json
import sys

with open({{log!r}}, "a", encoding="utf-8") as out:
    out.write(json.dumps(sys.argv[1:]) + "\\n")
if any({REFUSED!r} in argument for argument in sys.argv[1:]):
    sys.stderr.write({OFFLINE_SAYS!r} + "\\n")
    sys.exit(1)
"""
_DRAFTS: tuple[JsonObject, ...] = (
    {"channel": "mail", "to": ["ayse@example.com"], "subject": "Weekly report", "body": REPORT},
    {"channel": "message", "to": ["+90 555 111 22 33"], "body": LATE},
    {"channel": "mail", "to": ["mert@example.com"], "subject": "Lunch", "body": LUNCH},
    {"channel": "mail", "to": ["deniz@example.com"], "subject": "Invoice", "body": f"The invoice is paid. {REFUSED}"},
    {"channel": "mail", "to": ["ece@example.com"], "subject": "Thanks", "body": "Thanks for today."},
    {"channel": "message", "to": ["+90 555 444 55 66"], "body": "See you tomorrow."},
)


def _turns() -> list[ScriptedTurn]:
    """One draft a turn, so that the cards come in this order; then the run ends."""
    return [
        *(ScriptedTurn(text="", calls=(ScriptedCall(tool=DRAFT_TOOL, arguments=draft),)) for draft in _DRAFTS),
        ScriptedTurn(
            text="",
            calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Six drafts wait for you.", "success": True}),),
        ),
    ]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _daemon(login_env: dict[str, str]) -> AsyncIterator[tuple[Runtime, RunManager, str]]:
    """The daemon in the home of the environment, whose model plays ``_turns``, served at the address it yields."""
    runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
    try:
        await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _turns()))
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
            server.should_exit = True
            stopping.set()
            await serving
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


async def _ended(runtime: Runtime, run_id: str) -> RunRecord:
    deadline: float = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        run: RunRecord = await runtime.store.get_run(run_id)
        if run.status in ("done", "failed", "stopped"):
            return run
        await asyncio.sleep(0.1)
    raise AssertionError(f"the run did not end in {WAIT_S} s")


def _stand_in(path: Path, log: Path) -> Path:
    """Write the stand-in of osascript at ``path``, writing down what it is given in ``log``."""
    path.write_text(_STAND_IN.replace("{log!r}", repr(str(log))), encoding="utf-8")
    path.chmod(0o755)
    return path


def _handed(log: Path) -> list[list[str]]:
    """What the stand-in of osascript was given, a call a line, with the script and its arguments."""
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


async def test_a_draft_goes_out_only_with_the_owners_send_and_with_the_words_it_was_sent_with(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log: Path = tmp_path / "osascript.jsonl"
    monkeypatch.setattr(osascript, "_OSASCRIPT", str(_stand_in(tmp_path / "osascript", log)))
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env) as (runtime, manager, address):
            run: RunRecord = await manager.start(
                "Write my emails", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, None, False, ()
            )
            assert (await _ended(runtime, run.id)).status == "done"
            events: list[EventRecord] = await runtime.store.list_events(run.id, 0, 1000)
            made: list[DraftRecord] = [
                DraftRecord.model_validate(event.data) for event in events if event.kind == DRAFT_CREATED_EVENT
            ]
            assert [draft.status for draft in made] == ["waiting"] * 6
            report, late, lunch, invoice, thanks, bye = made
            # The phone hears of each draft.
            told: PushMessage | None = push_message(
                next(event for event in events if event.kind == DRAFT_CREATED_EVENT), run
            )
            assert told is not None
            assert (told.title, told.body, told.route) == (
                "Dot drafted an email",
                "To ayse@example.com: Weekly report",
                f"#/runs/{run.id}",
            )
            assert _handed(log) == [], "a draft went out before the owner pressed Send"
            async with httpx.AsyncClient(
                base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=WAIT_S
            ) as client:

                async def send(draft: DraftRecord, cc: list[str], body: str) -> httpx.Response:
                    words: dict[str, str | list[str]] = {
                        "to": list(draft.to),
                        "cc": cc,
                        "subject": draft.subject,
                        "body": body,
                    }
                    return await client.post(f"/api/drafts/{draft.id}/send", json=words)

                # Changed, then sent: Mail gets the words of the card, the copy the owner added too.
                sent: httpx.Response = await send(report, ["mert@example.com"], REPORT_NOW)
                assert (sent.status_code, sent.json()["status"], sent.json()["body"]) == (200, "sent", REPORT_NOW)
                (handed,) = _handed(log)
                assert handed[:3] == ["-l", "AppleScript", "-e"] and 'tell application "Mail"' in handed[3]
                # The values come after --, so that one that starts with a dash is not read as an option.
                assert handed[4:] == ["--", "Weekly report", REPORT_NOW, "1", "ayse@example.com", "mert@example.com"]
                # Discarded: nothing goes out.
                dropped: httpx.Response = await client.post(f"/api/drafts/{lunch.id}/discard")
                assert dropped.json()["status"] == "discarded" and len(_handed(log)) == 1, dropped.text
                # Refused by the application: the draft says why and still waits; changed, it goes.
                refused: httpx.Response = await send(invoice, [], invoice.body)
                assert (refused.status_code, refused.json()["status"]) == (200, "failed"), refused.text
                assert OFFLINE_SAYS in refused.json()["error"]
                assert (await send(invoice, [], "The invoice is paid.")).json()["status"] == "sent"
                assert [call[5:] for call in _handed(log)[1:]] == [
                    ["Invoice", f"The invoice is paid. {REFUSED}", "1", "deniz@example.com"],
                    ["Invoice", "The invoice is paid.", "1", "deniz@example.com"],
                ]
                # A message goes to Messages.
                assert (await send(late, [], LATE)).json()["status"] == "sent"
                last: list[str] = _handed(log)[-1]
                assert 'tell application "Messages"' in last[3] and last[5:] == [LATE, "+90 555 111 22 33"]
                # A second press, here or on another screen, sends nothing.
                assert (await send(report, [], REPORT)).status_code == 409
                assert (await client.post(f"/api/drafts/{lunch.id}/discard")).status_code == 409
            assert len(_handed(log)) == 4
            assert [
                (await runtime.store.get_draft(draft.id)).status
                for draft in (report, late, lunch, invoice, thanks, bye)
            ] == ["sent", "sent", "discarded", "sent", "waiting", "waiting"]


async def test_a_draft_a_stopped_daemon_was_sending_is_not_sent_again(login_env: dict[str, str]) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            draft: DraftRecord = await runtime.store.add_draft(
                "run_x", "mail", ["a@example.com"], [], "Hi", "Hello.", None
            )
            await runtime.store.claim_draft(draft.id, ["a@example.com"], [], "Hi", "Hello.")
            assert await fail_unsettled_drafts(runtime.store, runtime.bus) == 1
            failed: DraftRecord = await runtime.store.get_draft(draft.id)
            assert (failed.status, failed.error) == ("failed", STOPPED_WHILE_SENDING)
            told: list[EventRecord] = await runtime.store.list_events("run_x", 0, 10)
            assert [event.kind for event in told] == [DRAFT_DECIDED_EVENT]
            assert await fail_unsettled_drafts(runtime.store, runtime.bus) == 0
        finally:
            await close_runtime(runtime)


async def test_the_draft_lock_map_empties_once_the_writers_of_a_decided_draft_finish(login_env: dict[str, str]) -> None:
    """Item 2047: many writers of one draft share its lock; once the draft is discarded and they are done, neither
    the lock nor the count of its users is left behind."""
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            chat: ThreadRecord = await runtime.store.create_thread("Write my emails", "test")
            run: RunRecord = await runtime.store.create_run(
                chat.id,
                "Write",
                "task",
                SCRIPTED_MODEL,
                None,
                "test",
                "medium",
                "standard",
                None,
                "yolo",
                False,
                None,
                None,
            )
            draft: DraftRecord = await runtime.store.add_draft(
                run.id, "mail", ["bob@example.com"], [], "Hi", "Body", None
            )

            inflight: list[int] = [0]

            async def write() -> None:
                async with _writing(runtime.store, draft.id):
                    inflight[0] += 1
                    assert inflight[0] == 1, "two writers held the draft's lock at once"
                    await asyncio.sleep(0.01)
                    inflight[0] -= 1

            await runtime.store.discard_draft(draft.id, None)
            await asyncio.gather(*(write() for _ in range(5)))
            assert draft.id not in _MAILBOX_LOCKS
            assert draft.id not in _MAILBOX_USERS
        finally:
            await close_runtime(runtime)
