"""While you were away (items 466 and 1424), through the daemon's routes on a store seeded as schedules, the other
starts of Dot's own (a reply's, an agent's work, a command in the background) and the owner's own chats leave it: the
runs Dot did on its own that ended or work since the moment, counted and listed with their names and their source; the
approvals answered for the owner in them and their helpers, not the owner's own, nor one from before the moment, nor one
of another chat; the drafts they wrote that wait; nothing of an approval's summary or arguments; an answer's secret
masked; the moment kept within the week."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.types import JsonObject
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.server.app import create_app
from dotagent.server.away import AWAY_WINDOW_S
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.db import Store
from dotagent.store.models import ApprovalRecord, RunRecord, ScheduleRecord, ThreadRecord

pytestmark = [pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "away-token"
OPUS: str = "anthropic:claude-opus-5-5"
_WAIT_S: float = 60.0
# A key the masking knows, in an answer; and marks of an approval's summary and arguments, which the view never carries.
_SECRET: str = "ghp_" + "a1B2c3D4e5" * 4
_SUMMARY_MARK: str = "summary-of-an-approval"
_ARGS_MARK: str = "argument-of-an-approval"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(f'[browser]\nheadless = true\n\n[models]\nmain = "{OPUS}"\n', encoding="utf-8")
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def client(runtime: Runtime) -> AsyncIterator[httpx.AsyncClient]:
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
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()


async def _run(store: Store, thread_id: str, goal: str, source: str, parent_run_id: str | None) -> RunRecord:
    return await store.create_run(
        thread_id,
        goal,
        "task",
        OPUS,
        parent_run_id,
        source,
        "high",
        "standard",
        None,
        "yolo",
        False,
        None,
        None,
    )


async def _decided(store: Store, run_id: str, decided_by: str, status: str) -> ApprovalRecord:
    asked: ApprovalRecord = await store.create_approval(run_id, "shell", _SUMMARY_MARK, "high", {"command": _ARGS_MARK})
    return await store.decide_approval(asked.id, "approved" if status == "approved" else "denied", decided_by, "")


async def _schedule_chat(store: Store, name: str) -> ThreadRecord:
    schedule: ScheduleRecord = await store.add_schedule(
        name, "0 3 * * *", None, "Look.", "task", time.time() + 86_400, UNSET_OPTIONS, None, True
    )
    chat: ThreadRecord = await store.create_thread(f"{name} · now", "schedule")
    await store.link_schedule_thread(chat.id, schedule.id)
    return chat


async def test_the_digest_counts_what_schedules_did_and_what_was_decided_in_their_runs(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    store: Store = runtime.store
    nightly: ThreadRecord = await _schedule_chat(store, "nightly build")
    built: RunRecord = await _run(store, nightly.id, "Check the build.", "schedule", None)
    owners: ThreadRecord = await store.create_thread("My chat", "ui")
    mine: RunRecord = await _run(store, owners.id, "Tidy the notes.", "ui", None)
    # A decision made before the moment is not news.
    await _decided(store, built.id, "yolo", "approved")
    await asyncio.sleep(0.05)
    since: float = time.time()
    await asyncio.sleep(0.05)
    for _ in range(3):
        await _decided(store, built.id, "yolo", "approved")
    await _decided(store, built.id, "reviewer", "denied")
    # A helper's decision is its run's; the owner's own answer, and a decision in the owner's chat, are not counted.
    helper: RunRecord = await _run(store, nightly.id, "Look closer.", "delegate", built.id)
    await _decided(store, helper.id, "yolo", "approved")
    await _decided(store, built.id, "ui", "approved")
    await _decided(store, mine.id, "yolo", "approved")
    await store.add_draft(built.id, "mail", ["team@example.com"], [], "Build report", "It passed.", None)
    await store.add_draft(mine.id, "mail", ["me@example.com"], [], "Notes", "Tidied.", None)
    await store.finish_run(built.id, "done", f"The build passed; pushed with {_SECRET}.\nDetails follow.")
    await store.finish_run(helper.id, "done", "Looked.")
    await store.finish_run(mine.id, "done", "Tidied.")
    broken: RunRecord = await _run(store, (await _schedule_chat(store, "backup")).id, "Back up.", "schedule", None)
    await store.finish_run(broken.id, "failed", "The disk was full.")
    shown: httpx.Response = await client.get("/api/away", params={"since": since})
    assert shown.status_code == 200, shown.text
    view: JsonObject = shown.json()
    assert (view["done"], view["failed"], view["cancelled"], view["working"]) == (1, 1, 0, 0)
    assert view["decisions"] == {"reviewer_approved": 0, "reviewer_denied": 1, "yolo_approved": 4, "yolo_denied": 0}
    assert view["decision_runs"] == [
        {"run_id": built.id, "title": "nightly build", "reviewer": 1, "yolo": 4, "denied": 1}
    ]
    assert view["drafts"] == 1
    rows: dict[str, JsonObject] = {str(row["run_id"]): row for row in view["runs"]}
    assert set(rows) == {built.id, broken.id}
    assert (rows[built.id]["title"], rows[broken.id]["title"]) == ("nightly build", "backup")
    assert str(rows[built.id]["answer"]).startswith("The build passed; pushed with")
    # Each run's chat (item 2289): a group chat's profile counts the runs of its team's chats by it.
    assert (rows[built.id]["thread_id"], rows[broken.id]["thread_id"]) == (nightly.id, broken.thread_id)
    for absent in (_SECRET, _SUMMARY_MARK, _ARGS_MARK):
        assert absent not in shown.text, absent
    # The moment is kept within the week.
    weekly: JsonObject = (await client.get("/api/away", params={"since": 0})).json()
    assert float(weekly["since"]) >= time.time() - AWAY_WINDOW_S - 60


async def test_the_route_lists_what_dot_did_under_every_source_the_card_names_and_not_what_the_owner_started(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    """Item 1424: a reply's run, an agent's work (which a run sent, so it has a parent), a watcher's run and a command
    that ended in the background are listed with their source, named by their chat; so is a run nobody started in an
    agent's own chat; the owner's own runs, in any chat, and the work an owner's run sent are not."""
    store: Store = runtime.store
    plain: ThreadRecord = await store.create_thread("Deploy the site", "ui")
    agent = await store.create_agent("Scout", "Finds leads", "", None, None, (), None, None)
    agents_chat: ThreadRecord = await store.create_thread("Scout", "ui", None, agent.id)
    await asyncio.sleep(0.05)
    since: float = time.time()
    await asyncio.sleep(0.05)
    reply: RunRecord = await _run(store, plain.id, "A reply came.", "reply", None)
    wanted: dict[str, RunRecord] = {
        "reply": reply,
        "team": await _run(store, agents_chat.id, "Write the offer.", "team", reply.id),
        "background": await _run(store, plain.id, "The command ended.", "background", None),
        "work_order": await _run(store, agents_chat.id, "The order came back.", "work_order", None),
        "watcher": await _run(store, plain.id, "A mail came in.", "watcher", None),
    }
    mine: RunRecord = await _run(store, agents_chat.id, "Tidy the notes.", "ui", None)
    # The work the owner's own run sent an agent: they wait for that run, and for the work in it.
    owners_work: RunRecord = await _run(store, agents_chat.id, "Write the offer.", "team", mine.id)
    for run in (*wanted.values(), mine, owners_work):
        await store.finish_run(run.id, "done", "Done.")
    shown: httpx.Response = await client.get("/api/away", params={"since": since})
    assert shown.status_code == 200, shown.text
    view: JsonObject = shown.json()
    rows: dict[str, JsonObject] = {str(row["run_id"]): row for row in view["runs"]}  # type: ignore[attr-defined]  # JSON
    assert set(rows) == {run.id for run in wanted.values()}
    assert {str(row["source"]): row["title"] for row in rows.values()} == {
        "reply": "Deploy the site",
        "team": "Scout",
        "background": "Deploy the site",
        "work_order": "Scout",
        "watcher": "Deploy the site",
    }
    assert view["done"] == 5 and mine.id not in rows and owners_work.id not in rows


async def test_the_moment_marked_read_is_dots_not_a_browsers_and_only_moves_on(client: httpx.AsyncClient) -> None:
    """``GET`` and ``POST /api/away/read`` (item 1356): no mark before a device sets one, a mark never moves back, and
    one in the future is held at now."""
    before: float = time.time()
    first: JsonObject = (await client.get("/api/away/read")).json()
    if first["read_at"] is None:
        marked: httpx.Response = await client.post("/api/away/read", json={"until": before - 100})
        assert marked.status_code == 200, marked.text
        assert marked.json()["read_at"] == before - 100
    older: JsonObject = (await client.post("/api/away/read", json={"until": 1.0})).json()
    assert float(older["read_at"]) >= before - 100
    ahead: JsonObject = (await client.post("/api/away/read", json={"until": time.time() + 10_000})).json()
    assert before <= float(ahead["read_at"]) <= time.time()
    assert (await client.get("/api/away/read")).json() == ahead
    # Two devices marking at once never leave the mark behind the later one.
    now: float = time.time()
    both = await asyncio.gather(
        client.post("/api/away/read", json={"until": now}), client.post("/api/away/read", json={"until": now - 50})
    )
    assert all(answer.status_code == 200 for answer in both)
    assert float((await client.get("/api/away/read")).json()["read_at"]) >= now
    refused: httpx.Response = await client.post("/api/away/read", json={"until": -1})
    assert refused.status_code == 422, refused.text
