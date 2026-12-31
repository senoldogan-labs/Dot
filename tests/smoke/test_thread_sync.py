"""The phone's sync contract (item 1686) on a real server in a throw-away home: a chat's view holds its queue, its
helper in another chat with what it does now and the helper's ask, at a revision that every change moves, whichever
process writes (a second connection to the database plays a ``dotx`` command); the list's stream tells each move as
``thread_changed``, a deleted chat among them, whose view is then 404. A chat's stream carries a run that starts later
in the chat and the helper it starts, an event told late with an id lower than one sent, and after a break goes on
from the client's cursors with nothing lost. No model is called."""

import asyncio
import base64
import json
import re
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent import events as events_module
from dotagent.agent.helper_reports import DetachedHelper, keep_detached
from dotagent.agent.manager import RunManager
from dotagent.agent.pages import PAGE_EVENT
from dotagent.config import load_config
from dotagent.core.paths import db_path, ensure_layout
from dotagent.core.types import JsonValue
from dotagent.llm.types import Message
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.thread_sync import ThreadView, follow_thread, watch_revisions
from dotagent.store import db as db_module
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, EventRecord, RunRecord, ShownPage, ThreadRecord
from dotagent.tools.cards import CARDS_EVENT

pytestmark = pytest.mark.asyncio

TOKEN: str = "thread-sync-token"
_MODEL: str = "ollama:none"
_WAIT_S: float = 20.0
_BEAT_S: float = 0.05
_QUIET_S: float = 0.5


@dataclass(frozen=True)
class Served:
    runtime: Runtime
    http: httpx.AsyncClient


@dataclass(frozen=True)
class Frame:
    kind: str
    event: EventRecord


@pytest.fixture
def quick_watch(monkeypatch: pytest.MonkeyPatch) -> None:
    """The daemon looks for moved chats every ``_BEAT_S``, for a test about what a look tells and not how often it
    comes. Named in ``usefixtures``, it is set before ``served`` starts the watch, so the first beat is short too."""
    monkeypatch.setattr("dotagent.server.thread_sync.WATCH_S", _BEAT_S)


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
    watching: asyncio.Task[None] = asyncio.create_task(watch_revisions(runtime.store, runtime.bus))
    try:
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(0.05)
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_WAIT_S
        ) as http:
            yield Served(runtime=runtime, http=http)
    finally:
        watching.cancel()
        stopping.set()
        server.should_exit = True
        await serving
        await manager.shutdown()
        await close_runtime(runtime)


async def _frames(response: httpx.Response) -> AsyncIterator[Frame]:
    kind: str = ""
    data: str = ""
    async for line in response.aiter_lines():
        if line.startswith("event: "):
            kind = line.removeprefix("event: ")
        elif line.startswith("data: "):
            data = line.removeprefix("data: ")
        elif line == "" and kind:
            yield Frame(kind=kind, event=EventRecord.model_validate_json(data))
            kind, data = "", ""


async def _run(store: Store, thread_id: str, parent: str | None, goal: str = "goal") -> RunRecord:
    return await store.create_run(
        thread_id, goal, "task", _MODEL, parent, "test", "medium", "standard", None, "ask", False, None, None
    )


async def _changed(frames: AsyncIterator[Frame], thread_id: str) -> dict[str, object]:
    """The data of the next ``thread_changed`` of the chat."""
    async with asyncio.timeout(_WAIT_S):
        async for frame in frames:
            if frame.kind == "thread_changed" and frame.event.data["thread_id"] == thread_id:
                return frame.event.data
    raise AssertionError("the stream ended")


async def _changed_after(frames: AsyncIterator[Frame], thread_id: str, revision: int) -> dict[str, object]:
    """The data of the first ``thread_changed`` of the chat past ``revision``. The daemon looks for moved chats once a
    beat, so a stream just opened may first hear of a change the chat's view already held (item 3956). One wait covers
    them all: a daemon that told the same old change for ever would fail the test, not hold it up (item 3960)."""
    async with asyncio.timeout(_WAIT_S):
        while True:
            change: dict[str, object] = await _changed(frames, thread_id)
            if int(change["revision"]) > revision:  # type: ignore[call-overload]  # JSON
                return change


def _rename_elsewhere(database: Path, thread_id: str) -> None:
    """A write of another process (a dotx command): a connection of its own, no store, no bus."""
    connection: sqlite3.Connection = sqlite3.connect(database, timeout=10)
    try:
        connection.execute("UPDATE threads SET title = 'Named by a command' WHERE id = ?", (thread_id,))
        connection.commit()
    finally:
        connection.close()


@pytest.mark.usefixtures("quick_watch")
async def test_a_chats_view_holds_its_state_at_a_revision_that_every_writer_moves(served: Served) -> None:
    store: Store = served.runtime.store
    http: httpx.AsyncClient = served.http
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    root: RunRecord = await _run(store, chat.id, None)
    await served.runtime.bus.emit(root.id, "assistant", {"step": 1, "text": "Started a helper."}, True)
    await store.finish_run(root.id, "done", "ok")
    elsewhere: ThreadRecord = await store.create_thread("Helper's chat", "delegate")
    helper: RunRecord = await _run(
        store, elsewhere.id, root.id, "Run the tests of the store for run_mwupcdl7_a9d338. Then report what failed."
    )
    await store.set_run_status(helper.id, "running")
    await served.runtime.bus.emit(helper.id, "tool_call", {"tool": "shell", "args": {"command": "pytest -q"}}, True)
    await store.hold_queue(chat.id)
    await store.add_queued(
        chat.id, "And then the docs.", (), "task", None, None, "standard", None, NO_PICKS, None, None, None, "ui"
    )
    ask = await store.create_approval(helper.id, "shell", "Push the branch", "handoff", {})

    answer: httpx.Response = await http.get(f"/api/threads/{chat.id}/view")
    assert answer.status_code == 200, answer.text
    view: dict[str, object] = answer.json()
    first: int = int(view["revision"])  # type: ignore[call-overload]  # JSON
    assert first > 0
    assert [run["id"] for run in view["runs"]] == [root.id]  # type: ignore[attr-defined, index]
    assert view["newest"]["run"]["id"] == root.id  # type: ignore[index, call-overload]
    assert [event["kind"] for event in view["newest_events"]] == ["assistant"]  # type: ignore[attr-defined, index]
    # The phone's "Chat space used" reads the context from the run detail: the newest events need not hold the scaffold.
    # The run's model runs on this Mac (item 4077), so the meter's window is the one the loop uses for it, not the
    # cloud budget.
    assert view["newest"]["context_tokens"] == served.runtime.config.providers.ollama.num_ctx  # type: ignore[index, call-overload]
    assert view["queue"]["held"] is True  # type: ignore[index, call-overload]
    assert view["queue"]["messages"][0]["text"] == "And then the docs."  # type: ignore[index, call-overload]
    assert (await http.get("/api/threads/thread_missing/view")).status_code == 404
    (shown,) = view["helpers"]  # type: ignore[misc]
    assert (shown["run_id"], shown["thread_id"], shown["status"]) == (helper.id, elsewhere.id, "running")
    assert (shown["provider"], shown["model"], shown["effort"]) == ("ollama", "none", "medium")
    assert (shown["step"]["tool"], shown["step"]["target"]) == ("shell", "pytest -q")
    assert shown["step"]["line"] == "Running a command" and shown["stop"] == f"/api/runs/{helper.id}/cancel"
    assert shown["title"] == "Run the tests of the store for." and shown["blocking"] is True
    assert view["background"] == []
    assert [one["id"] for one in view["asks"]] == [ask.id]  # type: ignore[attr-defined, index]
    listed: dict[str, object] = (await http.get("/api/threads/view")).json()
    (row,) = [one for one in listed["threads"] if one["summary"]["id"] == chat.id]  # type: ignore[attr-defined]
    assert (row["revision"], row["asks"]) == (first, 1)
    # Its run ended: no run of it waits on the helper, and nothing works in the background yet (item 1920).
    assert (row["helpers"], row["background"]) == (0, [])

    gone: ThreadRecord = await store.create_thread("To delete", "ui")
    async with http.stream("GET", "/api/threads/stream") as stream:
        assert stream.status_code == 200
        frames: AsyncIterator[Frame] = _frames(stream)
        async with aclosing(frames):
            # A list read before the stream was open knows from this whether it is behind (item 3709).
            opened: Frame = await anext(frames)
            newest: int = await store.newest_thread_revision()
            assert (opened.kind, opened.event.data) == ("synchronized", {"revision": newest, "runs": {}})
            assert (await http.patch(f"/api/threads/{chat.id}", json={"title": "Renamed"})).status_code == 204
            renamed: dict[str, object] = await _changed_after(frames, chat.id, first)
            assert renamed["deleted"] is False
            assert (await http.patch(f"/api/threads/{chat.id}", json={"pinned": True})).status_code == 204
            pinned: dict[str, object] = await _changed(frames, chat.id)
            assert int(pinned["revision"]) > int(renamed["revision"])  # type: ignore[call-overload]
            # Another process writes: no bus of this daemon hears it, the revision tells it.
            await asyncio.to_thread(_rename_elsewhere, db_path(), chat.id)
            named: dict[str, object] = await _changed(frames, chat.id)
            assert int(named["revision"]) > int(pinned["revision"])  # type: ignore[call-overload]
            # The helper let go to the background (its parent no longer waits for it) moves the chat, as the view says.
            await keep_detached(
                store,
                DetachedHelper(
                    helper_run_id=helper.id, parent_run_id=root.id, thread_id=chat.id, step=None, since=time.time()
                ),
            )
            released: dict[str, object] = await _changed(frames, chat.id)
            view = (await http.get(f"/api/threads/{chat.id}/view")).json()
            assert view["revision"] == released["revision"]
            assert view["helpers"][0]["blocking"] is False  # type: ignore[index, call-overload]
            assert [(one["kind"], one["id"]) for one in view["background"]] == [("helper", helper.id)]  # type: ignore[attr-defined]
            listed = (await http.get("/api/threads/view")).json()
            (row,) = [one for one in listed["threads"] if one["summary"]["id"] == chat.id]  # type: ignore[attr-defined]
            assert row["helpers"] == 0, "a helper let go is waited on by no run"
            assert [(one["kind"], one["id"]) for one in row["background"]] == [("helper", helper.id)]
            # The helper's end, in its own chat, moves the parent's chat too.
            await store.finish_run(helper.id, "done", "tests pass")
            ended: dict[str, object] = await _changed(frames, chat.id)
            view = (await http.get(f"/api/threads/{chat.id}/view")).json()
            assert view["revision"] == ended["revision"]
            assert view["thread"]["title"] == "Named by a command"  # type: ignore[index, call-overload]
            assert view["helpers"][0]["step"] is None  # type: ignore[index, call-overload]
            assert view["helpers"][0]["blocking"] is False  # type: ignore[index, call-overload]
            deleted: httpx.Response = await http.request("DELETE", "/api/threads", json={"ids": [gone.id]})
            assert deleted.status_code == 200, deleted.text
            told: dict[str, object] = await _changed(frames, gone.id)
            assert told["deleted"] is True
    assert (await http.get(f"/api/threads/{gone.id}/view")).status_code == 404


@pytest.mark.usefixtures("quick_watch")
async def test_a_write_that_is_taken_back_is_in_no_view_and_hides_no_later_change(served: Served) -> None:
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    kept: RunRecord = await _run(store, chat.id, None)
    before: int = await store.thread_revision(chat.id)
    written: asyncio.Event = asyncio.Event()
    let_go: asyncio.Event = asyncio.Event()

    async def fails_half_way() -> None:
        await store._db.execute("UPDATE threads SET title = 'Never' WHERE id = ?", (chat.id,))
        await store._db.execute("UPDATE runs SET status = 'failed' WHERE id = ?", (kept.id,))
        written.set()
        await let_go.wait()
        raise ValueError("the write fails here")

    async with served.http.stream("GET", "/api/threads/stream") as response:
        frames: AsyncIterator[Frame] = _frames(response)
        writing: asyncio.Task[None] = asyncio.create_task(store._unit(fails_half_way))
        await written.wait()
        views: list[asyncio.Task[httpx.Response]] = [
            asyncio.create_task(served.http.get(path)) for path in (f"/api/threads/{chat.id}/view", "/api/threads/view")
        ]
        # Long enough for a view that does not wait to be read, and for several looks of the watch at the revisions.
        await asyncio.wait(views, timeout=_QUIET_S)
        let_go.set()
        with pytest.raises(ValueError, match="fails here"):
            await writing
        one, listed = [(await view).json() for view in views]
        assert one["revision"] == before and one["thread"]["title"] == "Chat"
        assert [run["status"] for run in one["runs"]] == [kept.status]
        assert [(row["summary"]["title"], row["revision"]) for row in listed["threads"]] == [("Chat", before)]
        # The revision the lost write had taken goes to this one, which the stream tells.
        await store.rename_thread(chat.id, "Named")
        revision: int = await store.thread_revision(chat.id)
        told: dict[str, object] = await _changed(frames, chat.id)
        while told["revision"] != revision:
            told = await _changed(frames, chat.id)


async def test_a_cold_chat_view_includes_pages_and_charts_from_older_runs_in_its_window(served: Served) -> None:
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Charts", "ui")
    earlier: RunRecord = await _run(store, chat.id, None)
    page: ShownPage = await store.add_shown_page(earlier.id, "Sales", "<p>Chart</p>")
    event: EventRecord = await store.add_event(earlier.id, PAGE_EVENT, {"page_id": page.id, "title": page.title})
    chart: EventRecord = await store.add_event(
        earlier.id,
        CARDS_EVENT,
        {
            "version": 1,
            "cards": [
                {"kind": "table", "title": "Rows", "columns": ["A"], "rows": [["1"]]},
                {
                    "kind": "chart",
                    "title": "Sales",
                    "chart_type": "bar",
                    "x": ["Jan"],
                    "series": [{"name": "2026", "values": [3]}],
                },
            ],
        },
    )
    await store.add_event(
        earlier.id,
        CARDS_EVENT,
        {"version": 1, "cards": [{"kind": "choice", "prompt": "Go?", "options": ["Yes", "No"]}]},
    )
    await store.add_event(earlier.id, PAGE_EVENT, {"page_id": "../api/status", "title": "Not a page"})
    # A cards member that is not an object is skipped, never parsed: the chat's view still answers.
    odd: EventRecord = await store.add_event(
        earlier.id,
        CARDS_EVENT,
        {"version": 1, "cards": ["oops", 7, None, {"kind": "chart", "title": "Odd", "chart_type": "pie", "x": ["a"]}]},
    )
    # A products card (item 2123) is drawn by the phone too, so its event is a shown one.
    products: EventRecord = await store.add_event(
        earlier.id,
        CARDS_EVENT,
        {"version": 1, "cards": [{"kind": "products", "title": "Mini PCs", "items": []}]},
    )
    # A post card (item 2188) is drawn by the phone too: a run's posts older than the newest run's tail reach the view.
    posts: EventRecord = await store.add_event(
        earlier.id,
        CARDS_EVENT,
        {"version": 1, "cards": [{"kind": "post", "platform": "x", "state": "draft", "text": "A draft"}]},
    )
    earlier_draft: EventRecord = await store.add_event(
        earlier.id,
        CARDS_EVENT,
        {"version": 1, "cards": [{"kind": "post_draft", "platform": "X", "account": "@me", "text": "Old"}]},
    )

    await store.add_event(earlier.id, "assistant", {"text": "Words are not shown events.", "step": 1})
    await store.finish_run(earlier.id, "done", "The chart is above.")
    latest: RunRecord = await _run(store, chat.id, None)

    address: str = f"/api/threads/{chat.id}/view"
    answer: httpx.Response = await served.http.get(address)
    assert answer.status_code == 200, answer.text
    view: ThreadView = ThreadView.model_validate_json(answer.content)
    assert view.newest is not None and view.newest.run.id == latest.id
    assert view.shown_events == [event, chart, odd, products, posts, earlier_draft], (
        "a card event without a chart, products or a post, and a malformed page stay out"
    )
    assert event not in view.newest_events

    narrow: httpx.Response = await served.http.get(address, params={"tail": 1})
    assert narrow.status_code == 200, narrow.text
    assert ThreadView.model_validate_json(narrow.content).shown_events == []


async def _lane_run(store: Store, chat_id: str, goal: str) -> RunRecord:
    lane: ThreadRecord | None = await store.create_lane(chat_id, goal, 10)
    assert lane is not None
    return await _run(store, lane.id, None, goal)


async def test_a_burst_of_side_tasks_does_not_evict_a_page_or_split_a_hold_from_its_end(
    served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = served.runtime.store
    chat = await store.create_thread("Chat", "ui")
    first = await _run(store, chat.id, None)
    page = await store.add_shown_page(first.id, "The report", "<p>Ready</p>")
    shown = await store.add_event(first.id, PAGE_EVENT, {"page_id": page.id, "title": page.title})
    await store.add_event(first.id, "started_beside", {"run_id": "run_old", "thread_id": "thread_old", "text": "Old."})
    held = await store.add_event(first.id, "reaction_hold", {"step": 1})
    starts = [
        await store.add_event(
            first.id, "started_beside", {"run_id": f"run_{n}", "thread_id": f"thread_{n}", "text": "Side."}
        )
        for n in range(199)
    ]
    released = await store.add_event(first.id, "reaction_hold_ended", {"reason": "released", "held_s": 2.3})
    await store.finish_run(first.id, "done", "Done.")
    latest = await _run(store, chat.id, None)

    address = f"/api/threads/{chat.id}/view"
    reopened = ThreadView.model_validate_json((await served.http.get(address)).content)
    # The latest release costs two of the 200 transition slots, not the page's slot or a 201st slot.
    assert reopened.shown_events == [shown, held, *starts[1:], released]

    # With one place left for that pair, neither half pushes out a newer start or appears on its own.
    monkeypatch.setattr("dotagent.server.thread_sync.MOST_TASK_TRANSITIONS", 3)
    newer = [await store.add_event(latest.id, event.kind, event.data) for event in starts[:2]]
    cut = ThreadView.model_validate_json((await served.http.get(address)).content)
    assert cut.shown_events == [shown, *newer]


async def test_a_chats_view_and_row_hold_the_runs_and_waiting_words_of_its_tasks(
    served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4043: a task stands in the chat it was asked in. The chat's view holds its tasks' runs that were at work
    within the page, with what their rows draw and the owner's words waiting for them; a steer moves its revision, a
    rewind takes out the tasks sent after the cut, the row speaks of the newest of them and counts their asks; a task's
    own view is as before."""
    store: Store = served.runtime.store
    bus = served.runtime.bus
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    first: RunRecord = await _run(store, chat.id, None, "First.")
    await store.finish_run(first.id, "done", "One.")
    early: RunRecord = await _lane_run(store, chat.id, "Find a dentist.")
    await store.finish_run(early.id, "done", "Dr. Mehta.")
    long: RunRecord = await _lane_run(store, chat.id, "Write the report.")
    await store.set_run_status(long.id, "running")
    second: RunRecord = await _run(store, chat.id, None, "Second.")
    await store.finish_run(second.id, "done", "Two.")
    await store.add_event(second.id, "attachments", {"files": []})
    attached: EventRecord = await store.add_event(long.id, "attachments", {"files": []})
    chart: EventRecord = await store.add_event(
        long.id,
        CARDS_EVENT,
        {"version": 1, "cards": [{"kind": "chart", "title": "S", "chart_type": "bar", "x": ["a"], "series": []}]},
    )
    picture: EventRecord = await store.add_event(
        long.id, "tool_result", {"tool": "generate_image", "ok": True, "images": ["a.png"]}
    )
    await store.add_event(long.id, "tool_result", {"tool": "generate_image", "ok": False, "images": []})
    await store.add_event(long.id, "tool_result", {"tool": "shell", "ok": True, "text": "output"})
    await store.add_event(long.id, "steer", {"text": "A note.", "files": [], "vouches": False, "of_dot": True})
    await store.add_queued(
        long.thread_id, "And a summary.", (), "task", None, None, "standard", None, NO_PICKS, None, None, None, "ui"
    )
    await store.add_queued_answer(long, "apr_asked", "Yes", "ui", ())
    ask = await store.create_approval(long.id, "shell", "Push the branch", "handoff", {})
    address: str = f"/api/threads/{chat.id}/view"

    before_steer: int = (await served.http.get(address)).json()["revision"]
    steered: EventRecord = await bus.emit(long.id, "steer", {"text": "Also the numbers.", "files": []}, True)
    assert (await served.http.get(address)).json()["revision"] > before_steer
    ended: EventRecord = await store.add_event(long.id, "run_finished", {"status": "done", "result": "The report."})
    await store.finish_run(long.id, "done", "The report.")
    third: RunRecord = await _run(store, chat.id, None, "Third.")
    await store.finish_run(third.id, "done", "Three.")

    page: ThreadView = ThreadView.model_validate_json((await served.http.get(address, params={"tail": 2})).content)
    assert [run.id for run in page.runs] == [second.id, third.id] and page.older
    assert [run.id for run in page.lane_runs] == [long.id], "older than the page, and ended inside it"
    assert [event.id for event in page.shown_events] == [attached.id, chart.id, picture.id, steered.id, ended.id]
    assert [message.text for message in page.lane_queue] == ["And a summary."] and page.queue.messages == []
    for reason, held in (("tasks", []), ("owner", [long.thread_id])):
        await store.hold_queue(long.thread_id, reason)
        waits: ThreadView = ThreadView.model_validate_json((await served.http.get(address)).content)
        assert waits.lane_queue_held == held, f"a queue held for a free place starts by itself: {reason}"
        assert waits.revision > page.revision
    await store.release_queue(long.thread_id)
    assert page.asks == [], "a task's ask is answered in the task"
    older: ThreadView = ThreadView.model_validate_json(
        (await served.http.get(address, params={"tail": 2, "before": second.id})).content
    )
    assert [run.id for run in older.runs] == [first.id] and not older.older
    assert [run.id for run in older.lane_runs] == [early.id, long.id]

    own: ThreadView = ThreadView.model_validate_json(
        (await served.http.get(f"/api/threads/{long.thread_id}/view")).content
    )
    assert [run.id for run in own.runs] == [long.id] and own.lane_runs == [] and own.lane_queue == []
    assert own.shown_events == [chart] and [one.id for one in own.asks] == [ask.id]

    with monkeypatch.context() as patched:
        patched.setattr("dotagent.server.thread_sync.MOST_LANE_RUNS", 1)
        cut: ThreadView = ThreadView.model_validate_json((await served.http.get(address)).content)
    assert [run.id for run in cut.runs] == [second.id, third.id] and cut.older
    assert [run.id for run in cut.lane_runs] == [long.id]

    last: RunRecord = await _lane_run(store, chat.id, "Book the dentist.")
    await store.finish_run(last.id, "done", "Booked for Monday.")
    listed: dict[str, object] = (await served.http.get("/api/threads/view")).json()
    (row,) = [one for one in listed["threads"] if one["summary"]["id"] == chat.id]  # type: ignore[attr-defined]
    summary: dict[str, object] = row["summary"]
    assert (summary["last_message"], summary["last_role"]) == ("Booked for Monday.", "assistant")
    assert summary["latest_created_at"] == last.created_at
    assert float(summary["updated_at"]) >= last.created_at  # type: ignore[arg-type]  # JSON
    assert (summary["latest_run_id"], row["asks"], row["ask"]["kind"]) == (third.id, 1, "approval")

    await store.rewind_chat(third.id, [third.id])
    after: ThreadView = ThreadView.model_validate_json((await served.http.get(address)).content)
    assert [run.id for run in after.lane_runs] == [early.id, long.id]
    assert after.summary is not None and after.summary.last_message == "Two."


async def test_a_chats_view_holds_the_drafts_that_still_take_an_answer(served: Served) -> None:
    """A draft of the chat's run that waits, and one whose send failed, are in the view; a discarded one is not (the
    view once asked for a status no draft has, and held none)."""
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    root: RunRecord = await _run(store, chat.id, None)
    waiting = await store.add_draft(root.id, "mail", ["a@example.com"], [], "Waits", "Hello", None)
    failed = await store.add_draft(root.id, "mail", ["b@example.com"], [], "Failed", "Hello", None)
    await store.claim_draft(failed.id, ["b@example.com"], [], "Failed", "Hello")
    await store.settle_draft(failed.id, "Mail is not set up")
    dropped = await store.add_draft(root.id, "message", ["+358401234567"], [], "", "Hi", None)
    await store.discard_draft(dropped.id, None)

    view: dict[str, object] = (await served.http.get(f"/api/threads/{chat.id}/view")).json()
    shown: list[tuple[str, str]] = [(one["id"], one["status"]) for one in view["drafts"]]  # type: ignore[attr-defined]
    assert shown == [(waiting.id, "waiting"), (failed.id, "failed")]


async def test_a_chats_view_holds_the_questions_its_runs_left_until_they_are_answered(served: Served) -> None:
    """A question and a secret's card that a run left and went on without (``question_left``) wait for the owner as a
    card the run waits for does: the phone's dock reads them from the view, and the list counts them (item 2223: the
    view held only the cards a run waited for, so the phone never offered a question the run left). An answered one
    is gone from both."""
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    root: RunRecord = await _run(store, chat.id, None)
    question_args: dict[str, JsonValue] = {
        "question": "Which plan?",
        "options": [{"label": "Basic", "description": "", "recommended": True}],
        "multiple": False,
    }
    secret_args: dict[str, JsonValue] = {"label": "The code Stripe sent", "why": "to sign in", "name": "CODE"}
    question = await served.runtime.approvals.leave(root.id, "ask_user", "Which plan?", "question", question_args)
    secret = await served.runtime.approvals.leave(root.id, "ask_secret", "The code Stripe sent", "secret", secret_args)
    answered = await served.runtime.approvals.leave(root.id, "ask_user", "Which day?", "question", {})
    await served.runtime.approvals.resolve(answered.id, True, "ui", "Monday", None)
    await store.finish_run(root.id, "done", "ok")

    view: dict[str, object] = (await served.http.get(f"/api/threads/{chat.id}/view")).json()
    shown: list[tuple[str, str, str]] = [(one["id"], one["status"], one["severity"]) for one in view["asks"]]  # type: ignore[attr-defined]
    assert shown == [(question.id, "left", "question"), (secret.id, "left", "secret")]
    assert view["asks"][0]["args"]["options"][0]["label"] == "Basic"  # type: ignore[index, call-overload]
    listed: dict[str, object] = (await served.http.get("/api/threads/view")).json()
    (row,) = [one for one in listed["threads"] if one["summary"]["id"] == chat.id]  # type: ignore[attr-defined]
    assert row["asks"] == 2

    await served.runtime.approvals.resolve(question.id, False, "ui", "", None)
    view = (await served.http.get(f"/api/threads/{chat.id}/view")).json()
    assert [one["id"] for one in view["asks"]] == [secret.id]  # type: ignore[attr-defined, index]


@pytest.mark.usefixtures("quick_watch")
async def test_a_step_the_gate_decided_comes_as_its_event_alone_and_a_card_skipped_elsewhere_leaves_the_chat(
    served: Served,
) -> None:
    """Item 4451: each step the gate decided by itself moved its chat, so a phone that showed it read the view and the
    whole list again for a record that neither holds. A card that waits, and its end on another phone, still move it."""
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    run: RunRecord = await _run(store, chat.id, None)
    got: list[EventRecord] = []
    async with served.http.stream("GET", f"/api/threads/{chat.id}/stream", params={"cursors": f"{run.id}:0"}) as stream:
        frames: AsyncIterator[Frame] = _frames(stream)
        async with aclosing(frames):
            before: int = int((await _until_synchronized(frames, got))["revision"])  # type: ignore[call-overload]
            await served.runtime.approvals.record_automatic(
                run.id, "shell", "List files", "low", {"command": "ls"}, "approved", "reviewer", "read only"
            )
            (step,) = await store.list_events(run.id, 0, 10)
            assert step.kind == "approval_auto"
            await _until(frames, got, {step.id})
            card = await served.runtime.approvals.leave(run.id, "ask_user", "Which plan?", "question", {})
            asked: dict[str, object] = await _changed_after(frames, chat.id, before)
            assert asked["revision"] == before + 1, "the step moved the chat as well"
            skipped: httpx.Response = await served.http.post(
                f"/api/approvals/{card.id}/decision", json={"approve": False}
            )
            assert skipped.status_code == 200, skipped.text
            ended: dict[str, object] = await _changed_after(frames, chat.id, before + 1)
            view: dict[str, object] = (await served.http.get(f"/api/threads/{chat.id}/view")).json()
            assert (view["revision"], view["asks"]) == (ended["revision"], [])


async def test_a_chats_view_holds_no_attachment_of_a_mail_that_waits_and_every_word_of_it(served: Served) -> None:
    """Item 4216: a mail kept for the owner's yes went to the phone with its file at every look at its chat, among the
    asks and among the questions its run left."""
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Mail", "ui")
    run: RunRecord = await _run(store, chat.id, None)
    file: str = base64.b64encode(b"x" * 60_000).decode("ascii")
    letter: str = "A long letter. " * 2_000
    small: JsonValue = {"name": "b.txt", "content": "aGk="}
    args: dict[str, JsonValue] = {"body": letter, "attachments": [{"name": "a.pdf", "content": file}, small]}
    kept = await store.create_left_approval(run.id, "mail", "send it", "high", args)
    await store.finish_run(run.id, "done", "It waits.")

    answer: httpx.Response = await served.http.get(f"/api/threads/{chat.id}/view")

    assert file[:1_000] not in answer.text
    view: ThreadView = ThreadView.model_validate_json(answer.text)
    assert view.newest is not None
    shown: dict[str, JsonValue] = {
        "body": letter,
        "attachments": [{"name": "a.pdf", "content": "<60000 bytes>"}, small],
    }
    assert [one.args for one in (*view.asks, *view.newest.questions)] == [shown, shown]
    # What a kept step sends after the owner's yes.
    assert (await store.get_approval(kept.id)).args == args


async def _until_synchronized(frames: AsyncIterator[Frame], got: list[EventRecord]) -> dict[str, object]:
    async with asyncio.timeout(_WAIT_S):
        async for frame in frames:
            if frame.kind == "synchronized":
                return frame.event.data
            if frame.event.id > 0:
                got.append(frame.event)
    raise AssertionError("the stream ended before it was synchronized")


async def _until(frames: AsyncIterator[Frame], got: list[EventRecord], wanted: set[int]) -> None:
    async with asyncio.timeout(_WAIT_S):
        async for frame in frames:
            if frame.event.id > 0:
                got.append(frame.event)
            if wanted <= {event.id for event in got}:
                return
    raise AssertionError("the stream ended")


async def test_a_chats_stream_carries_new_runs_and_helpers_and_goes_on_from_the_cursors_after_a_break(
    served: Served,
) -> None:
    store: Store = served.runtime.store
    bus = served.runtime.bus
    http: httpx.AsyncClient = served.http
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    elsewhere: ThreadRecord = await store.create_thread("Helper's chat", "delegate")
    first: RunRecord = await _run(store, chat.id, None)
    told: list[int] = [(await bus.emit(first.id, "assistant", {"step": n}, True)).id for n in range(3)]
    await store.finish_run(first.id, "done", "ok")
    held: list[EventRecord] = []

    async with http.stream("GET", f"/api/threads/{chat.id}/stream", params={"cursors": f"{first.id}:{told[1]}"}) as s:
        assert s.status_code == 200
        frames: AsyncIterator[Frame] = _frames(s)
        async with aclosing(frames):
            synced: dict[str, object] = await _until_synchronized(frames, held)
            assert told[2] in {event.id for event in held}
            assert synced["runs"] == {first.id: told[2]}
            # A run that starts later in the chat and the helper it starts come on the same stream.
            second: RunRecord = await _run(store, chat.id, None)
            await bus.emit(second.id, "run_queued", {"goal": "goal", "parent_run_id": None}, True)
            step: EventRecord = await bus.emit(second.id, "tool_call", {"tool": "delegate"}, True)
            helper: RunRecord = await _run(store, elsewhere.id, second.id)
            await bus.emit(helper.id, "run_queued", {"goal": "goal", "parent_run_id": second.id}, True)
            # Told late: stored first, with the lower id, and published after an event of another run.
            late: EventRecord = await store.add_event(second.id, "assistant", {"step": 2, "text": "late"})
            sooner: EventRecord = await bus.emit(helper.id, "assistant", {"step": 1}, True)
            assert late.id < sooner.id
            bus.publish(late)
            await _until(frames, held, {step.id, sooner.id, late.id})
            renamed: httpx.Response = await http.patch(f"/api/threads/{chat.id}", json={"title": "On the stream"})
            assert renamed.status_code == 204
            await _changed(frames, chat.id)
    ids: list[int] = [event.id for event in held]
    assert len(ids) == len(set(ids)), "one stream sends an event once"

    # A break: what is stored meanwhile, an event never told on any bus among it, comes when the client is back.
    newest: dict[str, int] = {}
    for event in held:
        newest[event.run_id] = max(event.id, newest.get(event.run_id, 0))
    missed: list[int] = [
        (await bus.emit(second.id, "assistant", {"step": 3}, True)).id,
        (await store.add_event(helper.id, "assistant", {"step": 2})).id,
        (await bus.emit(helper.id, "tool_call", {"tool": "shell"}, True)).id,
    ]
    again: list[EventRecord] = []
    cursors: str = ",".join(f"{run_id}:{at}" for run_id, at in newest.items())
    async with http.stream("GET", f"/api/threads/{chat.id}/stream", params={"cursors": cursors}) as s:
        frames = _frames(s)
        async with aclosing(frames):
            await _until_synchronized(frames, again)
    again_ids: list[int] = [event.id for event in again]
    assert len(again_ids) == len(set(again_ids))
    assert set(missed) <= set(again_ids), "nothing stored during the break is lost"
    # What came again is what the client held already (the stream reads a little behind each cursor): kept once by id.
    # The event it named first as its cursor is one it held, and is not sent on that stream (item 4225).
    assert set(again_ids) - set(missed) <= {told[1], *ids}
    stored: set[int] = {
        event.id
        for run_id in (first.id, second.id, helper.id)
        for event in await store.list_events(run_id, 0, 500)
        if event.kind != "loop_state"
    }
    assert stored == set(ids) | set(again_ids), "every stored event of the chat's runs and its helper came"


async def test_a_steps_thinking_and_words_reach_the_chats_stream_as_they_are_written(served: Served) -> None:
    """The owner's report of 2026-11-25 (the iPhone app's words came late): every live delta of a run, its thinking and
    its words (id 0, never stored), comes on the chat's stream in order, about as soon as it is said; the tokens said
    within DELTA_BATCH_S of each other come joined in one frame of their kind (item 1926), so a phone wakes about twelve
    times a second, not once a token."""
    store: Store = served.runtime.store
    bus = served.runtime.bus
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    run: RunRecord = await _run(store, chat.id, None)
    opened: EventRecord = await bus.emit(run.id, "run_started", {}, True)
    said: list[tuple[str, float]] = []
    came: list[tuple[str, str, float]] = []
    async with served.http.stream(
        "GET", f"/api/threads/{chat.id}/stream", params={"cursors": f"{run.id}:{opened.id}"}
    ) as s:
        frames: AsyncIterator[Frame] = _frames(s)
        async with aclosing(frames):
            await _until_synchronized(frames, [])

            async def say() -> None:
                for n in range(40):
                    kind: str = "thinking" if n < 20 else "text"
                    said.append((f"piece {n};", time.monotonic()))
                    await bus.emit(
                        run.id, "delta", {"kind": kind, "text": f"piece {n};", "step": 1, "says": "either"}, False
                    )
                    await asyncio.sleep(0.02)

            saying: asyncio.Task[None] = asyncio.create_task(say())
            async with asyncio.timeout(_WAIT_S):
                async for frame in frames:
                    if frame.kind == "delta":
                        came.append((str(frame.event.data["kind"]), str(frame.event.data["text"]), time.monotonic()))
                        if "".join(text for _, text, _ in came).endswith("piece 39;"):
                            break
            await saying
    thinking: str = "".join(text for kind, text, _ in came if kind == "thinking")
    words: str = "".join(text for kind, text, _ in came if kind == "text")
    assert thinking == "".join(f"piece {n};" for n in range(20)), "every piece of the thinking came, in order"
    assert words == "".join(f"piece {n};" for n in range(20, 40)), "every word came, in order, never with the thinking"
    assert len(came) < 30, f"tokens 20 ms apart come joined: {len(came)} frames for 40 tokens"
    # When each piece came: the frame that carried it.
    arrived: dict[str, float] = {}
    for _, text, at in came:
        for piece in text.split(";")[:-1]:
            arrived[f"{piece};"] = at
    late: list[float] = [arrived[text] - when for text, when in said]
    # Order and completeness are the contract; the time is checked on the median, with a ceiling a loaded runner keeps.
    assert sorted(late)[len(late) // 2] < 0.15, f"half the deltas came later than 150 ms: {sorted(late)}"
    assert max(late) < 1.0, f"a delta came {max(late):.3f} s after it was said"


async def test_a_phone_that_shows_no_words_is_sent_only_the_batches_that_change_its_screen(served: Served) -> None:
    """Item 4254: with live words off a phone draws only that words or thinking are there, which came last and whether
    the words are past the mascot's length. A stream that says so (``X-Dot-Live-Words: off``) is sent the batches that
    change those, and the first one after another event of the run; a stream that says nothing is sent every batch, and
    both are sent the same stored events."""
    store: Store = served.runtime.store
    bus = served.runtime.bus
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    run: RunRecord = await _run(store, chat.id, None)
    opened: EventRecord = await bus.emit(run.id, "run_started", {}, True)
    long: str = "\u015eimdi ilk sat\u0131rlar\u0131 okuyorum, bir saniye l\u00fctfen. "
    said: list[tuple[str, str]] = [
        ("thinking", "Read it. "),
        ("thinking", "Then more. "),  # thinking is there already
        ("text", long),
        ("text", "Left out. "),  # the words are past the mascot's length and came last already
        ("thinking", "Think again. "),  # thinking is the newest now
        ("tool_call", ""),
        ("text", "After the call. "),
        ("tool_result", ""),
    ]
    params: dict[str, str] = {"cursors": f"{run.id}:{opened.id}"}
    path: str = f"/api/threads/{chat.id}/stream"
    async with (
        served.http.stream("GET", path, params=params) as every,
        served.http.stream("GET", path, params=params, headers={"X-Dot-Live-Words": "off"}) as few,
    ):
        readers: list[AsyncIterator[Frame]] = [_frames(every), _frames(few)]
        for frames in readers:
            await _until_synchronized(frames, [])
        for kind, text in said:
            if text:
                await bus.emit(run.id, "delta", {"kind": kind, "text": text, "step": 1, "says": "either"}, False)
            else:
                await bus.emit(run.id, kind, {"call_id": "c1", "tool": "shell"}, True)
        came: list[tuple[str, list[str]]] = []
        for frames in readers:
            words: str = ""
            stored: list[str] = []
            async with asyncio.timeout(_WAIT_S):
                async for frame in frames:
                    if frame.kind == "delta":
                        words += str(frame.event.data["text"])
                    elif frame.event.id > 0:
                        stored.append(frame.kind)
                    if frame.kind == "tool_result":
                        break
            came.append((words, stored))
    assert came[0] == ("".join(text for _, text in said), ["tool_call", "tool_result"])
    assert came[1] == (f"Read it. {long}Think again. After the call. ", ["tool_call", "tool_result"])


async def test_a_phone_that_asks_for_the_newest_first_is_synchronized_before_a_long_runs_history(
    served: Served,
) -> None:
    """Item 4445: the older events of a long run come after ``synchronized`` for a phone that asks for it so
    (``X-Dot-Newest-First: on``); one that does not is sent them in order before it, as ever."""
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    run: RunRecord = await _run(store, chat.id, None)
    story: list[int] = [
        (await served.runtime.bus.emit(run.id, "assistant", {"text": str(step)}, True)).id for step in range(450)
    ]
    path: str = f"/api/threads/{chat.id}/stream"
    params: dict[str, str] = {"cursors": f"{run.id}:0"}
    async with served.http.stream("GET", path, params=params, headers={"X-Dot-Newest-First": "on"}) as response:
        frames: AsyncIterator[Frame] = _frames(response)
        first: list[EventRecord] = []
        await _until_synchronized(frames, first)
        assert [event.id for event in first] == story[-100:], "synchronized does not wait for the older ones"
        older: list[EventRecord] = []
        await _until(frames, older, set(story[:-100]))
        assert [event.id for event in older] == story[:-100]
    async with served.http.stream("GET", path, params=params) as response:
        whole: list[EventRecord] = []
        await _until_synchronized(_frames(response), whole)
        assert [event.id for event in whole] == story


async def test_words_held_go_out_before_the_next_event_and_another_chats_words_never_come(served: Served) -> None:
    """Item 1926: the words held for joining go out before any event that follows them (a step's stored reply, a tool
    call), in the order they were said; another chat's words neither come nor send the held ones early; a new step's
    words are not joined to the last step's."""
    store: Store = served.runtime.store
    bus = served.runtime.bus
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    other: ThreadRecord = await store.create_thread("Other", "ui")
    run: RunRecord = await _run(store, chat.id, None)
    stranger: RunRecord = await _run(store, other.id, None)
    opened: EventRecord = await bus.emit(run.id, "run_started", {}, True)
    came: list[tuple[str, str]] = []
    async with served.http.stream(
        "GET", f"/api/threads/{chat.id}/stream", params={"cursors": f"{run.id}:{opened.id}"}
    ) as s:
        frames: AsyncIterator[Frame] = _frames(s)
        async with aclosing(frames):
            await _until_synchronized(frames, [])
            for text in ("Hel", "lo "):
                await bus.emit(run.id, "delta", {"kind": "text", "text": text, "step": 1, "says": "either"}, False)
            await bus.emit(
                stranger.id, "delta", {"kind": "text", "text": "not ours", "step": 1, "says": "either"}, False
            )
            await bus.emit(run.id, "delta", {"kind": "text", "text": "there", "step": 1, "says": "either"}, False)
            await bus.emit(run.id, "tool_call", {"call_id": "c1", "tool": "shell"}, True)
            await bus.emit(run.id, "delta", {"kind": "text", "text": "Next", "step": 2, "says": "either"}, False)
            await bus.emit(run.id, "delta", {"kind": "text", "text": " step", "step": 3, "says": "either"}, False)
            async with asyncio.timeout(_WAIT_S):
                async for frame in frames:
                    if frame.kind in ("delta", "tool_call"):
                        came.append((frame.kind, str(frame.event.data.get("text", ""))))
                        if len(came) == 4:
                            break
    assert came == [("delta", "Hello there"), ("tool_call", ""), ("delta", "Next"), ("delta", " step")]


async def test_a_view_of_no_chat_and_a_cursor_of_another_chats_run_are_refused(served: Served) -> None:
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    other: ThreadRecord = await store.create_thread("Other", "ui")
    stranger: RunRecord = await _run(store, other.id, None)
    assert (await served.http.get("/api/threads/thr_none/view")).status_code == 404
    refused: httpx.Response = await served.http.get(
        f"/api/threads/{chat.id}/stream", params={"cursors": f"{stranger.id}:1"}
    )
    assert refused.status_code == 404, refused.text
    # A helper older than the view's newest 50 is still the chat's: its cursor is taken.
    root: RunRecord = await _run(store, chat.id, None)
    elsewhere: ThreadRecord = await store.create_thread("Helpers' chat", "delegate")
    oldest: RunRecord = await _run(store, elsewhere.id, root.id)
    for _ in range(55):
        await _run(store, elsewhere.id, root.id)
    await store.finish_run(root.id, "done", "ok")
    async with served.http.stream(
        "GET", f"/api/threads/{chat.id}/stream", params={"cursors": f"{oldest.id}:0"}
    ) as taken:
        assert taken.status_code == 200
    malformed: httpx.Response = await served.http.get(f"/api/threads/{chat.id}/stream", params={"cursors": "x"})
    assert malformed.status_code == 422, malformed.text
    assert json.loads(malformed.text)


async def test_a_drop_does_not_read_again_the_whole_history_of_an_old_runs_finished_helper(
    served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The third pre-push review of item 1686: after a drop the stream widened every followed run to its helpers, so
    the finished helper of a run the phone named in its cursors was read again from its first event at every drop."""
    store: Store = served.runtime.store
    bus = served.runtime.bus
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    elsewhere: ThreadRecord = await store.create_thread("Helper's chat", "delegate")
    old: RunRecord = await _run(store, chat.id, None)
    said: EventRecord = await bus.emit(old.id, "assistant", {"step": 1, "text": "done"}, True)
    helper: RunRecord = await _run(store, elsewhere.id, old.id)
    helper_ids: set[int] = {(await bus.emit(helper.id, "assistant", {"step": n}, True)).id for n in range(3)}
    await store.finish_run(helper.id, "done", "ok")
    await store.finish_run(old.id, "done", "ok")
    monkeypatch.setattr(events_module, "_QUEUE_SIZE", 4)
    manager: RunManager = RunManager(served.runtime)
    monkeypatch.setattr(manager, "active_run_ids", set)
    context: ServerContext = ServerContext(
        runtime=served.runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=1,
        started_at=time.time(),
        stopping=asyncio.Event(),
    )
    try:
        async with aclosing(follow_thread(context, chat.id, {old.id: said.id}, None, None)) as stream:
            async with asyncio.timeout(_WAIT_S):
                assert b"event: synchronized" in await anext(stream)
            for number in range(10):
                await bus.emit(old.id, "assistant", {"step": number}, True)
            after: RunRecord = await _run(store, chat.id, None)
            wanted: int = (await bus.emit(after.id, "assistant", {"step": 1}, True)).id
            got: set[int] = set()
            async with asyncio.timeout(_WAIT_S):
                while wanted not in got:
                    for found in re.findall(rb"^id: (\d+)$", await anext(stream), re.MULTILINE):
                        got.add(int(found))
            assert not got & helper_ids, "the old run's finished helper was read again after the drop"
    finally:
        await manager.shutdown()


async def test_a_helper_that_starts_and_ends_during_a_drop_still_comes(
    served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fourth pre-push review of item 1686: a helper of a run the stream follows through a cursor, made, stored and
    finished while the bus dropped events, must still come."""
    store: Store = served.runtime.store
    bus = served.runtime.bus
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    elsewhere: ThreadRecord = await store.create_thread("Helper's chat", "delegate")
    root: RunRecord = await _run(store, chat.id, None)
    said: EventRecord = await bus.emit(root.id, "assistant", {"step": 1, "text": "working"}, True)
    monkeypatch.setattr(events_module, "_QUEUE_SIZE", 4)
    manager: RunManager = RunManager(served.runtime)
    monkeypatch.setattr(manager, "active_run_ids", set)
    context: ServerContext = ServerContext(
        runtime=served.runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=1,
        started_at=time.time(),
        stopping=asyncio.Event(),
    )
    try:
        async with aclosing(follow_thread(context, chat.id, {root.id: said.id}, None, None)) as stream:
            async with asyncio.timeout(_WAIT_S):
                assert b"event: synchronized" in await anext(stream)
            helper: RunRecord = await _run(store, elsewhere.id, root.id)
            wanted: set[int] = {(await bus.emit(helper.id, "assistant", {"step": n}, True)).id for n in range(2)}
            await store.finish_run(helper.id, "done", "ok")
            for number in range(10):
                await bus.emit(root.id, "assistant", {"step": number}, True)
            await bus.emit(root.id, "assistant", {"step": 2}, True)
            got: set[int] = set()
            async with asyncio.timeout(_WAIT_S):
                while not wanted <= got:
                    for found in re.findall(rb"^id: (\d+)$", await anext(stream), re.MULTILINE):
                        got.add(int(found))
    finally:
        await manager.shutdown()


async def test_a_page_of_older_runs_holds_a_run_made_at_the_same_instant_as_the_one_it_starts_before(
    served: Served,
) -> None:
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Chat", "ui")
    runs: list[RunRecord] = [await _run(store, chat.id, None) for _ in range(3)]
    await asyncio.to_thread(_same_instant, db_path(), [run.id for run in runs])
    seen: list[str] = []
    before: str | None = None
    for _ in range(3):
        params: dict[str, str] = {"tail": "1"} if before is None else {"tail": "1", "before": before}
        page: dict[str, object] = (await served.http.get(f"/api/threads/{chat.id}/view", params=params)).json()
        (only,) = page["runs"]  # type: ignore[misc]
        seen.append(only["id"])
        before = only["id"]
    assert sorted(seen) == sorted(run.id for run in runs)


def _same_instant(database: Path, run_ids: list[str]) -> None:
    connection: sqlite3.Connection = sqlite3.connect(database, timeout=10)
    try:
        connection.executemany("UPDATE runs SET created_at = 1000.0 WHERE id = ?", [(run_id,) for run_id in run_ids])
        connection.commit()
    finally:
        connection.close()


async def test_the_home_search_finds_what_a_chat_said_and_refuses_an_empty_query(served: Served) -> None:
    """The phone's home search (item 1882): `GET /api/threads/search` finds a chat by a word of its history, folded as
    the index folds it, and says nothing of a chat that does not hold it; an empty query is refused."""
    store: Store = served.runtime.store
    said: ThreadRecord = await store.create_thread("Car", "ui")
    other: ThreadRecord = await store.create_thread("Other", "ui")
    said_run: RunRecord = await _run(store, said.id, None)
    await _run(store, other.id, None)
    await store.append_messages(said.id, [_said("user", "Book the Lastikçi garage for Friday")])
    await store.append_messages(other.id, [_said("user", "Water the plants")])
    found: httpx.Response = await served.http.get("/api/threads/search", params={"q": "LASTIKCI"})
    assert found.status_code == 200
    hits: list[dict[str, object]] = found.json()
    assert [hit["thread_id"] for hit in hits] == [said.id]
    assert "[Lastikçi]" in str(hits[0]["snippet"])
    assert hits[0]["run_id"] == said_run.id, "the web opens the chat on the run the message is of"
    none: httpx.Response = await served.http.get("/api/threads/search", params={"q": "nothing-said-here"})
    assert none.json() == []
    empty: httpx.Response = await served.http.get("/api/threads/search", params={"q": ""})
    assert empty.status_code == 422


async def test_the_files_search_finds_attached_and_written_files_under_the_owners_chat(served: Served) -> None:
    """The Files chip of the chat search: `GET /api/threads/search/files` finds a file the owner attached and one a
    helper wrote, by any part of its name folded, each under the chat the owner sees, newest first; a write the tool
    refused is no file, and a word no file holds finds nothing."""
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Taxes", "ui")
    helper_chat: ThreadRecord = await store.create_thread("Helper", "ui")
    run: RunRecord = await _run(store, chat.id, None)
    helper: RunRecord = await _run(store, helper_chat.id, run.id)
    files: list[JsonValue] = [{"id": "att_1_ab", "name": "Vergi-Özeti.pdf", "kind": "pdf", "size": 10}]
    await store.add_event(run.id, "attachments", {"files": files})
    home: str = str(Path.home())
    for call, path, ok in (("c1", f"{home}/Desktop/vergi-notes.md", True), ("c2", "/tmp/vergi-refused.md", False)):
        await store.add_event(helper.id, "tool_call", {"call_id": call, "tool": "write_file", "args": {"path": path}})
        await store.add_event(helper.id, "tool_result", {"call_id": call, "tool": "write_file", "ok": ok})
    found: httpx.Response = await served.http.get("/api/threads/search/files", params={"q": "VERGI"})
    assert found.status_code == 200
    hits: list[dict[str, object]] = found.json()
    assert [(hit["thread_id"], hit["kind"], hit["name"], hit["path"]) for hit in hits] == [
        (chat.id, "made", "vergi-notes.md", "~/Desktop/vergi-notes.md"),
        (chat.id, "attachment", "Vergi-Özeti.pdf", "Vergi-Özeti.pdf"),
    ]
    assert [hit["run_id"] for hit in hits] == [run.id, run.id], (
        "a helper's file opens the owner's chat, not the helper's page"
    )
    assert hits[1]["attachment_id"] == "att_1_ab"
    ozet: httpx.Response = await served.http.get("/api/threads/search/files", params={"q": "ozeti"})
    assert [hit["name"] for hit in ozet.json()] == ["Vergi-Özeti.pdf"]
    none: httpx.Response = await served.http.get("/api/threads/search/files", params={"q": "nothing-named-so"})
    assert none.json() == []


async def test_the_files_search_reads_only_its_window_of_the_newest_calls_and_attachments(
    served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4226: the files search reads up to the newest writing calls and attachment events. With one write and
    one attachment event allowed, the newer ones are found; non-writing calls do not displace a file."""
    monkeypatch.setattr(db_module, "_FILE_CALLS_READ", 1)
    monkeypatch.setattr(db_module, "_FILE_ATTACHMENTS_READ", 1)
    store: Store = served.runtime.store
    chat: ThreadRecord = await store.create_thread("Window", "ui")
    run: RunRecord = await _run(store, chat.id, None)
    for name in ("pencere-old.pdf", "pencere-new.pdf"):
        await store.add_event(run.id, "attachments", {"files": [{"id": "att_1_ab", "name": name, "kind": "pdf"}]})
    for call, tool, path in (
        ("c1", "write_file", "/tmp/pencere-old.md"),
        ("c2", "read_file", "/tmp/other.md"),
        ("c3", "write_file", "/tmp/pencere-new.md"),
    ):
        await store.add_event(run.id, "tool_call", {"call_id": call, "tool": tool, "args": {"path": path}})
        await store.add_event(run.id, "tool_result", {"call_id": call, "tool": tool, "ok": True})
    found: httpx.Response = await served.http.get("/api/threads/search/files", params={"q": "pencere"})
    assert sorted(hit["name"] for hit in found.json()) == ["pencere-new.md", "pencere-new.pdf"]
    monkeypatch.setattr(db_module, "_FILE_CALLS_READ", 2)
    widened = await served.http.get("/api/threads/search/files", params={"q": "pencere"})
    assert sorted(hit["name"] for hit in widened.json()) == ["pencere-new.md", "pencere-new.pdf", "pencere-old.md"]


def _said(role: str, content: str) -> Message:
    return Message(
        role="user" if role == "user" else "assistant",
        content=content,
        images=(),
        tool_calls=(),
        tool_call_id=None,
        tool_name=None,
        thinking=None,
        raw=(),
        raw_origin=None,
    )
