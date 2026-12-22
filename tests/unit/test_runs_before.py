"""``before`` pages a chat's runs backwards (item 1360): the native phone app reads the newest runs of a chat, then the
ones before the oldest it holds, a page at a time, without asking for the whole chat again."""

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from pydantic import ValidationError

from dotagent.core.errors import InvalidValueError
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.views import RunsQuery
from dotagent.store.db import Store
from dotagent.store.models import RunCursor, RunRecord, ThreadRecord, read_run_cursor, run_cursor

TOKEN: str = "test-installation-token"
PORT: int = 18768


async def _run(store: Store, thread: ThreadRecord, goal: str) -> RunRecord:
    return await store.create_run(
        thread.id, goal, "task", "ollama:m", None, "test", "medium", "standard", None, "ask", False, None, None
    )


def _cursor_of(run: RunRecord) -> RunCursor:
    """The place the token the daemon gave ``run`` names, read back as the route reads a client's token."""
    cursor: RunCursor | None = read_run_cursor(run.cursor)
    if cursor is None:
        raise AssertionError(f"the daemon gave {run.id} a token it cannot read: {run.cursor!r}")
    return cursor


async def test_pages_walk_a_chat_back_once_each(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        other: ThreadRecord = await store.create_thread("o", "test")
        made: list[RunRecord] = [await _run(store, thread, f"goal {n}") for n in range(7)]
        await _run(store, other, "elsewhere")
        newest_first: list[str] = [run.id for run in reversed(made)]

        walked: list[str] = []
        before: float | None = None
        for _ in range(10):
            page: list[RunRecord] = await store.list_runs(3, thread.id, before)
            if not page:
                break
            walked.extend(run.id for run in page)
            before = page[-1].created_at
        assert walked == newest_first

        # Without ``before`` nothing changes: the newest page, and the page for no chat.
        assert [run.id for run in await store.list_runs(3, thread.id)] == newest_first[:3]
        assert len(await store.list_runs(100, None)) == 8
        # A time before the oldest run holds none; one after the newest holds all.
        assert await store.list_runs(10, thread.id, made[0].created_at) == []
        assert len(await store.list_runs(10, thread.id, made[-1].created_at + 1)) == 7
    finally:
        await store.close()


async def test_runs_made_at_the_same_instant_list_the_later_made_first(tmp_path: Path) -> None:
    """Item 3458: ``created_at`` alone does not order runs made at the same instant; the later made lists first,
    as the store's other newest-first run reads have it, so a chat's newest run is never the earlier of two."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        made: list[RunRecord] = [await _run(store, thread, f"goal {n}") for n in range(3)]
        await store._db.execute("UPDATE runs SET created_at = ? WHERE thread_id = ?", (made[0].created_at, thread.id))
        await store._db.commit()
        assert [run.id for run in await store.list_runs(10, thread.id)] == [run.id for run in reversed(made)]
        assert (await store.list_runs(1, thread.id))[0].id == made[-1].id
    finally:
        await store.close()


async def test_a_page_of_runs_made_at_the_same_instant_leaves_the_rest_for_the_next_page(tmp_path: Path) -> None:
    """Item 3636: the daemon gives each run an opaque cursor token and the client sends the oldest held run's
    back, so runs made at the same instant as it are not skipped: 61 of them page as 60 and then the one left,
    each run once. A client that sends ``before`` alone keeps the older reading."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        made: list[RunRecord] = [await _run(store, thread, f"goal {n}") for n in range(61)]
        await store._db.execute("UPDATE runs SET created_at = ? WHERE thread_id = ?", (made[0].created_at, thread.id))
        await store._db.commit()

        first: list[RunRecord] = await store.list_runs(60, thread.id)
        assert [run.id for run in first] == [run.id for run in reversed(made[1:])]
        second: list[RunRecord] = await store.list_runs_before_cursor(60, thread.id, _cursor_of(first[-1]))
        assert [run.id for run in second] == [made[0].id]
        assert await store.list_runs_before_cursor(60, thread.id, _cursor_of(second[-1])) == []
        # An older client sends the time alone and still gets the runs that began strictly before it.
        assert await store.list_runs(60, thread.id, first[-1].created_at) == []
        earlier: RunRecord = await _run(store, thread, "earlier")
        await store._db.execute("UPDATE runs SET created_at = ? WHERE id = ?", (made[0].created_at - 10, earlier.id))
        await store._db.commit()
        assert [run.id for run in await store.list_runs(60, thread.id, first[-1].created_at)] == [earlier.id]
    finally:
        await store.close()


async def test_equal_instants_across_several_pages_walk_once_each(tmp_path: Path) -> None:
    """Item 3636: groups of runs sharing an instant, paged through with the cursor, come back exactly once and in
    the order they list in (newest first, the later made of an instant first), another chat's runs left out."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        other: ThreadRecord = await store.create_thread("o", "test")
        made: list[RunRecord] = [await _run(store, thread, f"goal {n}") for n in range(25)]
        elsewhere: RunRecord = await _run(store, other, "elsewhere")
        base: float = made[0].created_at
        for index, run in enumerate(made):
            await store._db.execute("UPDATE runs SET created_at = ? WHERE id = ?", (base + index // 5, run.id))
        await store._db.execute("UPDATE runs SET created_at = ? WHERE id = ?", (base + 2, elsewhere.id))
        await store._db.commit()

        page: list[RunRecord] = await store.list_runs(4, thread.id)
        walked: list[str] = []
        for _ in range(10):
            if not page:
                break
            walked.extend(run.id for run in page)
            page = await store.list_runs_before_cursor(4, thread.id, _cursor_of(page[-1]))
        assert walked == [run.id for run in reversed(made)]
    finally:
        await store.close()


def test_the_query_takes_a_time_and_refuses_what_is_not_one() -> None:
    assert RunsQuery().before is None
    assert RunsQuery(before=1700000000.5).before == 1700000000.5
    assert RunsQuery().before_cursor is None
    token: str = run_cursor(1700000000.5, "run_1")
    assert RunsQuery(before=1700000000.5, before_cursor=token).before_cursor == token
    assert read_run_cursor(token) == RunCursor(created_at=1700000000.5, run_id="run_1")
    for bad in (0, -1, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            RunsQuery(before=bad)
    # A token that is not one the daemon could have given is refused, not read as a place in the list.
    for bad_token in ("", "run_1", "c1.", "c1.not-a-token!", "c2." + token[3:], run_cursor(1700000000.5, "\ud800")):
        assert read_run_cursor(bad_token) is None
        with pytest.raises(ValidationError):
            RunsQuery(before_cursor=bad_token)


async def test_a_cursor_the_daemon_did_not_give_for_this_list_is_refused(tmp_path: Path) -> None:
    """Item 3636: a well-formed token that names no run the store holds (its chat deleted since it was given), a
    run that began at another time than the token says (tampered with), or a run of another chat is refused, never
    read as the top of the list nor as an empty page that would end the chat's history early."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        other: ThreadRecord = await store.create_thread("o", "test")
        made: list[RunRecord] = [await _run(store, thread, f"goal {n}") for n in range(3)]
        elsewhere: RunRecord = await _run(store, other, "elsewhere")
        forged: list[RunCursor] = [
            RunCursor(created_at=made[-1].created_at, run_id="run_gone"),
            RunCursor(created_at=made[-1].created_at + 100, run_id=made[-1].id),
            _cursor_of(elsewhere),
        ]
        for cursor in forged:
            with pytest.raises(InvalidValueError):
                await store.list_runs_before_cursor(10, thread.id, cursor)
    finally:
        await store.close()


async def test_the_route_reads_the_cursor_and_refuses_a_bad_one_with_a_422(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3636, over HTTP: ``before_cursor`` takes the place of ``before``; a token that is not one, or one that
    names no run of the chat, is a 422 with the reason, never a 500 nor a page read from the top."""
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        folder: Path = tmp_path / name.lower()
        await asyncio.to_thread(folder.mkdir)
        monkeypatch.setenv(name, str(folder))
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        made: list[RunRecord] = [await _run(store, thread, f"goal {n}") for n in range(3)]
        await store._db.execute("UPDATE runs SET created_at = ? WHERE thread_id = ?", (made[0].created_at, thread.id))
        await store._db.commit()
        runtime = MagicMock()
        runtime.store = store
        runtime.config.server.reach = ()
        runtime.config.voice.live = False
        runtime.phone = None
        manager = MagicMock()
        manager.as_shown = lambda run: run
        ctx: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=PORT,
            started_at=0,
            stopping=asyncio.Event(),
            phones=None,
        )
        transport = httpx.ASGITransport(app=create_app(ctx))
        headers: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
        async with httpx.AsyncClient(transport=transport, base_url=f"http://127.0.0.1:{PORT}") as client:
            newest: httpx.Response = await client.get(
                "/api/runs", params={"thread_id": thread.id, "limit": 2}, headers=headers
            )
            assert newest.status_code == 200, newest.text
            oldest_held: dict[str, object] = newest.json()[-1]
            assert oldest_held["id"] == made[1].id
            page: httpx.Response = await client.get(
                "/api/runs",
                params={
                    "thread_id": thread.id,
                    "limit": 2,
                    "before": oldest_held["created_at"],
                    "before_cursor": oldest_held["cursor"],
                },
                headers=headers,
            )
            assert page.status_code == 200, page.text
            assert [run["id"] for run in page.json()] == [made[0].id]
            malformed: httpx.Response = await client.get(
                "/api/runs", params={"thread_id": thread.id, "before_cursor": "c1.not-a-token!"}, headers=headers
            )
            assert malformed.status_code == 422, malformed.text
            gone: httpx.Response = await client.get(
                "/api/runs",
                params={"thread_id": thread.id, "before_cursor": run_cursor(made[0].created_at, "run_gone")},
                headers=headers,
            )
            assert gone.status_code == 422, gone.text
            assert "names no run" in gone.json()["message"]
    finally:
        await store.close()
