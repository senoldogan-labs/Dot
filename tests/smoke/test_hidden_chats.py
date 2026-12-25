"""The chat lists on a real server in a throw-away home (items 2464 and 2465): a chat or an agent the owner hides is a
flag the lists read, nothing else (the chat stays, its revision moves for the phone, its asks are counted and shown,
an agent's schedules stay on); the code reviews' and the helpers' chats are in no list, left out before the list's
limit, yet reached by a link and the search, and listed again while one waits on the owner, whose ask the
approvals, the activity and the status count. No model is called."""

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.paths import ensure_layout
from dotagent.core.types import JsonObject, JsonValue
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.db import Store
from dotagent.store.models import AgentRecord, RunRecord, ScheduleOptions, ScheduleRecord, ThreadRecord

pytestmark = pytest.mark.asyncio

TOKEN: str = "hidden-chats-token"
_MODEL: str = "ollama:none"
_WAIT_S: float = 20.0


@dataclass(frozen=True)
class Served:
    runtime: Runtime
    http: httpx.AsyncClient


@pytest_asyncio.fixture
async def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Served]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    (tmp_path / "home" / "config.toml").write_text("[browser]\nheadless = true\n", encoding="utf-8")
    runtime: Runtime = await build_runtime(load_config(tmp_path / "home" / "config.toml"))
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
    try:
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(0.05)
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_WAIT_S
        ) as http:
            yield Served(runtime=runtime, http=http)
    finally:
        stopping.set()
        server.should_exit = True
        await serving
        await manager.shutdown()
        await close_runtime(runtime)


async def _chat(store: Store, title: str, source: str, answer: str) -> tuple[ThreadRecord, RunRecord]:
    """A chat of ``source`` with one ended run that answered ``answer``."""
    thread: ThreadRecord = await store.create_thread(title, source)
    run: RunRecord = await store.create_run(
        thread.id, title, "task", _MODEL, None, source, "medium", "standard", None, "ask", False, None, None
    )
    await store.finish_run(run.id, "done", answer)
    return thread, run


async def _json(response: httpx.Response) -> JsonValue:
    assert response.status_code == 200, response.text
    body: JsonValue = response.json()
    return body


async def _listed(http: httpx.AsyncClient, limit: int) -> dict[str, JsonObject]:
    """The chats of ``GET /api/threads`` by id, checked to be those of ``GET /api/threads/view``."""
    rows: JsonValue = await _json(await http.get("/api/threads", params={"limit": limit}))
    view: JsonValue = await _json(await http.get("/api/threads/view", params={"limit": limit}))
    assert isinstance(rows, list) and isinstance(view, dict) and isinstance(view["threads"], list)
    listed: dict[str, JsonObject] = {}
    for row in rows:
        assert isinstance(row, dict) and isinstance(row["id"], str)
        listed[row["id"]] = row
    viewed: list[str] = []
    for entry in view["threads"]:
        assert isinstance(entry, dict) and isinstance(entry["summary"], dict)
        viewed.append(str(entry["summary"]["id"]))
    assert viewed == list(listed), "the REST list and the phone's view list the same chats"
    return listed


async def _asks_in_view(http: httpx.AsyncClient, thread_id: str) -> int:
    view: JsonValue = await _json(await http.get("/api/threads/view"))
    assert isinstance(view, dict) and isinstance(view["threads"], list)
    for entry in view["threads"]:
        assert isinstance(entry, dict) and isinstance(entry["summary"], dict)
        if entry["summary"]["id"] == thread_id:
            asks: JsonValue = entry["asks"]
            assert isinstance(asks, int)
            return asks
    raise AssertionError(f"the chat {thread_id} is not in the view")


async def test_a_hidden_chat_keeps_everything_and_only_its_flag_and_revision_move(served: Served) -> None:
    store: Store = served.runtime.store
    chat, run = await _chat(store, "Plan the garden", "ui", "Tulips in October.")
    before: int = (await store.thread_revisions([chat.id]))[chat.id]
    assert (await served.http.patch(f"/api/threads/{chat.id}", json={"hidden": True})).status_code == 204
    listed: dict[str, JsonObject] = await _listed(served.http, 50)
    hidden_at: JsonValue = listed[chat.id]["hidden_at"]
    assert isinstance(hidden_at, float) and hidden_at <= time.time()
    # The phone reads a chat again when its revision moves: hiding moves it, in the same write.
    assert (await store.thread_revisions([chat.id]))[chat.id] > before
    # Nothing went: the chat, its run and what it said are all still there.
    assert (await store.get_run(run.id)).result == "Tulips in October."
    assert (await served.http.get(f"/api/threads/{chat.id}/view")).status_code == 200
    assert (await served.http.patch(f"/api/threads/{chat.id}", json={"hidden": False})).status_code == 204
    assert (await _listed(served.http, 50))[chat.id]["hidden_at"] is None
    assert (await served.http.patch("/api/threads/thr_missing", json={"hidden": True})).status_code == 404


async def test_a_hidden_chats_ask_and_a_payment_still_reach_the_owner(served: Served) -> None:
    store: Store = served.runtime.store
    chat, run = await _chat(store, "Pay the invoice", "ui", "")
    await store.create_left_approval(run.id, "browser_click", "Pay 40 EUR to the plumber", "payment", {})
    assert (await served.http.patch(f"/api/threads/{chat.id}", json={"hidden": True})).status_code == 204
    # Still listed, flagged hidden, with its ask counted: the pages keep a chat that waits on the owner in sight.
    assert chat.id in await _listed(served.http, 50)
    assert await _asks_in_view(served.http, chat.id) == 1
    activity: JsonValue = await _json(await served.http.get("/api/activity"))
    assert isinstance(activity, dict) and isinstance(activity["waiting"], list)
    assert [row["thread_id"] for row in activity["waiting"] if isinstance(row, dict)] == [chat.id]
    pending_run: RunRecord = await store.create_run(
        chat.id, "Pay", "task", _MODEL, None, "ui", "medium", "standard", None, "ask", False, None, None
    )
    await store.create_approval(pending_run.id, "browser_click", "Pay 40 EUR", "payment", {})
    status: JsonValue = await _json(await served.http.get("/api/status"))
    assert isinstance(status, dict) and status["pending_approvals"] == 1
    approvals: JsonValue = await _json(await served.http.get("/api/approvals", params={"status": "pending"}))
    assert isinstance(approvals, list) and len(approvals) == 1


async def test_a_hidden_agent_keeps_its_schedules_and_dot_cannot_be_hidden(served: Served) -> None:
    store: Store = served.runtime.store
    bot: AgentRecord = await store.create_agent("Hunter", "Finds jobs", "", None, None, (), None, None)
    schedule: ScheduleRecord = await store.add_schedule(
        "Morning jobs",
        "0 8 * * *",
        None,
        "Find new jobs",
        "task",
        time.time() + 3600,
        ScheduleOptions(
            model=None,
            effort=None,
            speed=None,
            approvals=None,
            goal_mode=None,
            timezone=None,
            history_runs=None,
            same_chat=None,
            stop_after_failures=None,
            notify=None,
            agent_id=bot.id,
            made_by_run=None,
        ),
        None,
        True,
    )
    hidden: JsonValue = await _json(await served.http.post(f"/api/agents/{bot.id}/hide"))
    assert isinstance(hidden, dict) and isinstance(hidden["hidden_at"], float)
    agents: JsonValue = await _json(await served.http.get("/api/agents"))
    assert isinstance(agents, list)
    shown: list[JsonValue] = [
        entry["record"]["hidden_at"]
        for entry in agents
        if isinstance(entry, dict) and isinstance(entry["record"], dict) and entry["record"]["id"] == bot.id
    ]
    assert shown == [hidden["hidden_at"]]
    # Hiding is a list's filter: the agent's schedule stays switched on, due when it was.
    kept: ScheduleRecord = await store.get_schedule(schedule.id)
    assert kept.enabled and kept.next_run_at == schedule.next_run_at
    back: JsonValue = await _json(await served.http.post(f"/api/agents/{bot.id}/unhide"))
    assert isinstance(back, dict) and back["hidden_at"] is None
    assert (await served.http.post("/api/agents/dot/hide")).status_code == 422
    assert (await served.http.post("/api/agents/agt_missing/hide")).status_code == 404


@pytest.mark.parametrize("source", ["review", "delegate"])
async def test_the_reviews_and_the_helpers_chats_are_in_no_list_before_its_limit_yet_reachable(
    served: Served, source: str
) -> None:
    store: Store = served.runtime.store
    mine, _ = await _chat(store, "Plan the garden", "ui", "Tulips in October.")
    quiet: list[ThreadRecord] = []
    for number in range(3):
        thread, _ = await _chat(store, f"Review {number}", source, f"VERDICT: PASS number {number} marigold")
        quiet.append(thread)
    # The three newer machine chats would fill a list of two; left out before the limit, the owner's chat is listed.
    assert list(await _listed(served.http, 2)) == [mine.id]
    # A link still opens one, and the search finds what it said.
    assert (await served.http.get(f"/api/threads/{quiet[0].id}/view")).status_code == 200
    hits: JsonValue = await _json(await served.http.get("/api/threads/search", params={"q": "marigold"}))
    assert isinstance(hits, list)
    assert {hit["thread_id"] for hit in hits if isinstance(hit, dict)} == {thread.id for thread in quiet}


async def test_a_helper_chat_that_waits_on_the_owner_is_listed_and_counted_until_answered(served: Served) -> None:
    source: str = "delegate"
    store: Store = served.runtime.store
    thread, run = await _chat(store, "Read the docs", source, "")
    assert thread.id not in await _listed(served.http, 50)
    left = await store.create_left_approval(run.id, "shell", "Run the tests?", "question", {})
    # While its ask waits, the chat is listed, counted and shown where every ask is.
    assert thread.id in await _listed(served.http, 50)
    assert await _asks_in_view(served.http, thread.id) == 1
    activity: JsonValue = await _json(await served.http.get("/api/activity"))
    assert isinstance(activity, dict) and isinstance(activity["waiting"], list)
    assert [row["thread_id"] for row in activity["waiting"] if isinstance(row, dict)] == [thread.id]
    await store.decide_approval(left.id, "approved", "user", "")
    assert thread.id not in await _listed(served.http, 50)
    # A pending ask of a run of it (an approval its run waits for) counts in the status, listed or not.
    asking: RunRecord = await store.create_run(
        thread.id, "Review", "task", _MODEL, None, source, "medium", "standard", None, "ask", False, None, None
    )
    await store.create_approval(asking.id, "shell", "git push", "high", {})
    status: JsonValue = await _json(await served.http.get("/api/status"))
    assert isinstance(status, dict) and status["pending_approvals"] == 1
    assert thread.id in await _listed(served.http, 50)
    approvals: JsonValue = await _json(await served.http.get("/api/approvals", params={"status": "pending"}))
    assert isinstance(approvals, list) and len(approvals) == 1
