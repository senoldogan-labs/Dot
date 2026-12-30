"""Saved outputs (item 2858): saving a shown page, its revisions when Dot shows it again, restoring one guarded by the
revision the caller saw, the list (pinned first, searched by title), the routes, and what deleting a chat removes."""

import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from dotagent.core.errors import DotError, NotFoundError, SavedOutputConflict
from dotagent.server.app import status_for
from dotagent.server.context import ServerContext
from dotagent.server.library import _pinned
from dotagent.server.routes_saved import saved_router
from dotagent.store.db import Store
from dotagent.store.models import GalleryAsset, RunRecord, SavedOutput, SavedRevision, ShownPage


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    opened: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield opened
    finally:
        await opened.close()


async def _run(store: Store, thread_id: str) -> RunRecord:
    run: RunRecord = await store.create_run(
        thread_id, "chart", "task", "ollama:x", None, "test", "low", "standard", None, "ask", False, None, None
    )
    await store.finish_run(run.id, "done", "done")
    return run


async def _page(store: Store, run: RunRecord, title: str, html: str) -> ShownPage:
    return await store.add_shown_page(run.id, title, f"<p>{html}</p>")


async def test_saving_a_page_gives_it_an_identity_and_a_first_revision(store: Store) -> None:
    thread = await store.create_thread("Quarter", "test")
    page: ShownPage = await _page(store, await _run(store, thread.id), "Q3 report", "v1")
    saved: SavedOutput = await store.save_page(page.id)
    assert (saved.title, saved.kind, saved.thread_id, saved.revision, saved.page_id) == (
        "Q3 report",
        "page",
        thread.id,
        1,
        page.id,
    )
    assert saved.id.startswith("saved_") and saved.pinned_at is None
    # Saving it again changes nothing.
    assert await store.save_page(page.id) == saved
    assert [revision.source for revision in await store.list_saved_revisions(saved.id)] == ["save"]
    with pytest.raises(NotFoundError):
        await store.save_page("page_nothing")


async def test_a_page_shown_again_under_the_title_is_the_next_revision_and_an_other_title_is_not(store: Store) -> None:
    thread = await store.create_thread("Quarter", "test")
    other = await store.create_thread("Other chat", "test")
    first: RunRecord = await _run(store, thread.id)
    saved: SavedOutput = await store.save_page((await _page(store, first, "Q3 report", "v1")).id)
    second: ShownPage = await _page(store, await _run(store, thread.id), "Q3 report", "v2")
    revised: SavedRevision | None = await store.revise_saved_output(second)
    assert revised is not None and (revised.revision, revised.page_id, revised.source) == (2, second.id, "update")
    assert await store.revise_saved_output(second) is None  # the same page again: nothing changed
    assert await store.revise_saved_output(await _page(store, await _run(store, thread.id), "Q3 report", "v2")) is None
    assert await store.revise_saved_output(await _page(store, first, "Another title", "x")) is None
    assert await store.revise_saved_output(await _page(store, await _run(store, other.id), "Q3 report", "x")) is None
    current: SavedOutput = await store.get_saved_output(saved.id)
    assert (current.revision, current.page_id) == (2, second.id)
    assert [r.revision for r in await store.list_saved_revisions(saved.id)] == [2, 1]
    # Saving the later page by hand, under the same title, is the same thing.
    third: ShownPage = await _page(store, await _run(store, thread.id), "Q3 report", "v3")
    assert (await store.save_page(third.id)).revision == 3


async def test_restoring_publishes_an_old_revision_as_the_new_current_one_and_guards_the_expected_one(
    store: Store,
) -> None:
    thread = await store.create_thread("Quarter", "test")
    run: RunRecord = await _run(store, thread.id)
    saved: SavedOutput = await store.save_page((await _page(store, run, "Q3 report", "v1")).id)
    await store.revise_saved_output(await _page(store, run, "Q3 report", "v2"))
    with pytest.raises(SavedOutputConflict):
        await store.restore_saved_revision(saved.id, 1, 1)  # the caller saw revision 1, 2 is current
    restored: SavedOutput = await store.restore_saved_revision(saved.id, 1, 2)
    assert restored.revision == 3
    revisions: list[SavedRevision] = await store.list_saved_revisions(saved.id)
    assert [(r.revision, r.source) for r in revisions] == [(3, "restore"), (2, "update"), (1, "save")]
    assert revisions[0].page_id not in {revisions[1].page_id, revisions[2].page_id}
    assert (await store.get_shown_page(restored.page_id)).html == "<p>v1</p>"
    assert (await store.get_shown_page(revisions[1].page_id)).html == "<p>v2</p>"
    # A second restore with the same expected revision lost the race; restoring the current one changes nothing.
    with pytest.raises(SavedOutputConflict):
        await store.restore_saved_revision(saved.id, 2, 2)
    assert await store.restore_saved_revision(saved.id, 3, 3) == restored
    with pytest.raises(NotFoundError):
        await store.restore_saved_revision(saved.id, 9, 3)
    with pytest.raises(NotFoundError):
        await store.restore_saved_revision("saved_nothing", 1, 1)


async def test_a_revision_outlives_the_page_the_store_lets_go(store: Store) -> None:
    thread = await store.create_thread("Quarter", "test")
    page: ShownPage = await _page(store, await _run(store, thread.id), "Q3 report", "v1")
    await store.save_page(page.id)
    plain: ShownPage = await _page(store, await _run(store, thread.id), "Plain", "p")
    await store._db.execute("UPDATE runs SET finished_at = ?", (time.time() - 3600.0,))
    await store._db.commit()
    await store.delete_events_of_runs_ended_before(time.time() - 60.0, ())
    assert (await store.get_shown_page(page.id)).title == "Q3 report"
    with pytest.raises(NotFoundError):
        await store.get_shown_page(plain.id)


async def test_the_list_has_the_pinned_first_then_the_latest_and_is_searched_by_title(store: Store) -> None:
    thread = await store.create_thread("Quarter", "test")
    run: RunRecord = await _run(store, thread.id)
    titles: list[str] = ["Budget", "İzmir trip", "Sales chart"]
    saved: list[SavedOutput] = [await store.save_page((await _page(store, run, t, t)).id) for t in titles]
    assert [o.title for o in await store.list_saved_outputs()] == ["Sales chart", "İzmir trip", "Budget"]
    await store.pin_saved_output(saved[0].id, True)
    await store.pin_saved_output(saved[2].id, True)
    assert [o.title for o in await store.list_saved_outputs()] == ["Sales chart", "Budget", "İzmir trip"]
    await store.pin_saved_output(saved[0].id, False)
    assert [o.title for o in await store.list_saved_outputs()] == ["Sales chart", "İzmir trip", "Budget"]
    assert [o.title for o in await store.list_saved_outputs("SALES")] == ["Sales chart"]
    assert [o.title for o in await store.list_saved_outputs("izmir")] == ["İzmir trip"]
    assert [o.title for o in await store.list_saved_outputs(" bud ")] == ["Budget"]
    assert await store.list_saved_outputs("nothing like it") == []
    assert [o.id for o in await store.list_saved_outputs(page_id=saved[1].page_id)] == [saved[1].id]
    with pytest.raises(NotFoundError):
        await store.pin_saved_output("saved_nothing", True)


async def test_the_librarys_pins_are_every_revision_of_what_is_pinned_read_at_once(store: Store) -> None:
    """Item 4427: the Library asked the store once more for each pinned output, so 500 pins took a quarter second."""
    thread = await store.create_thread("Quarter", "test")
    run: RunRecord = await _run(store, thread.id)
    assert await _pinned(store) == frozenset()
    first: ShownPage = await _page(store, run, "Q3 report", "v1")
    second: ShownPage = await _page(store, run, "Q3 report", "v2")
    report: SavedOutput = await store.save_page(first.id)
    await store.revise_saved_output(second)
    asset = GalleryAsset(path="notes.txt", name="notes.txt", kind="file")
    file: SavedOutput = await store.save_gallery_asset(thread.id, run.id, "item", asset)
    deleted: SavedOutput = await store.save_page((await _page(store, run, "Deleted", "d")).id)
    unpinned: SavedOutput = await store.save_page((await _page(store, run, "Unpinned", "u")).id)
    await store.save_page((await _page(store, run, "Never pinned", "n")).id)
    for output in (report, file, deleted, unpinned):
        await store.pin_saved_output(output.id, True)
    await store.pin_saved_output(unpinned.id, False)
    await store.delete_saved_output(deleted.id)
    asked: list[str] = []
    await store._db.set_trace_callback(asked.append)
    pinned: frozenset[str] = await _pinned(store)
    await store._db.set_trace_callback(None)
    assert pinned == {first.id, second.id, "asset_item"}
    assert len(asked) == 1, asked


async def test_deleting_a_chat_deletes_what_was_saved_from_it_and_nothing_else(store: Store) -> None:
    gone = await store.create_thread("Gone", "test")
    kept = await store.create_thread("Kept", "test")
    a: SavedOutput = await store.save_page((await _page(store, await _run(store, gone.id), "A", "a")).id)
    b: SavedOutput = await store.save_page((await _page(store, await _run(store, kept.id), "B", "b")).id)
    await store.delete_threads([gone.id])
    assert [o.id for o in await store.list_saved_outputs()] == [b.id]
    with pytest.raises(NotFoundError):
        await store.get_saved_output(a.id)
    rows = await store._all("SELECT output_id FROM saved_output_revisions", ())
    assert [row["output_id"] for row in rows] == [b.id]
    with pytest.raises(NotFoundError):
        await store.get_shown_page(a.page_id)


class _Runtime:
    def __init__(self, store: Store, workspace: Path) -> None:
        self.store: Store = store
        self.workspace: Path = workspace


class _Context:
    def __init__(self, store: Store, workspace: Path) -> None:
        self.runtime: _Runtime = _Runtime(store, workspace)


async def _answer(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, DotError)
    return JSONResponse({"error": str(error)}, status_code=status_for(error))


def _app(store: Store, workspace: Path) -> FastAPI:
    app: FastAPI = FastAPI()
    app.include_router(saved_router(cast(ServerContext, _Context(store, workspace))))
    app.add_exception_handler(DotError, _answer)
    return app


async def test_the_routes_save_list_pin_restore_and_delete(store: Store, tmp_path: Path) -> None:
    thread = await store.create_thread("Quarter", "test")
    run: RunRecord = await _run(store, thread.id)
    page: ShownPage = await _page(store, run, "Q3 report", "v1")
    app: FastAPI = _app(store, tmp_path)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://dot") as client:
        made: httpx.Response = await client.post("/api/saved", json={"page_id": page.id})
        again: httpx.Response = await client.post("/api/saved", json={"page_id": page.id})
        missing: httpx.Response = await client.post("/api/saved", json={"page_id": "page_nothing"})
        assert (made.status_code, again.status_code, missing.status_code) == (201, 200, 404)
        output: dict[str, object] = made.json()
        assert again.json() == output and output["title"] == "Q3 report" and output["revision"] == 1
        output_id: str = str(output["id"])

        await store.revise_saved_output(await _page(store, run, "Q3 report", "v2"))
        listed: httpx.Response = await client.get("/api/saved", params={"q": "q3"})
        assert [row["revision"] for row in listed.json()] == [2]
        by_page: httpx.Response = await client.get("/api/saved", params={"page_id": page.id})
        assert [row["id"] for row in by_page.json()] == [output_id]
        assert (await client.get("/api/saved", params={"q": "zzz"})).json() == []

        pinned: httpx.Response = await client.patch(f"/api/saved/{output_id}", json={"pinned": True})
        assert pinned.json()["pinned_at"] is not None
        assert (await client.patch(f"/api/saved/{output_id}", json={"pinned": "yes"})).status_code == 422

        detail: dict[str, object] = (await client.get(f"/api/saved/{output_id}")).json()
        assert [r["revision"] for r in detail["revisions"]] == [2, 1]  # type: ignore[attr-defined]

        stale: httpx.Response = await client.post(
            f"/api/saved/{output_id}/restore", json={"revision": 1, "expected_revision": 1}
        )
        assert stale.status_code == 409
        restored: httpx.Response = await client.post(
            f"/api/saved/{output_id}/restore", json={"revision": 1, "expected_revision": 2}
        )
        assert restored.status_code == 200
        assert [r["revision"] for r in restored.json()["revisions"]] == [3, 2, 1]
        assert restored.json()["output"]["revision"] == 3
        assert (
            await client.post(f"/api/saved/{output_id}/restore", json={"revision": 0, "expected_revision": 3})
        ).status_code == 422

        other = await store.create_thread("Travel", "test")
        sibling = await store.save_page((await _page(store, await _run(store, other.id), page.title, "keep")).id)
        assert (await client.delete(f"/api/saved/{output_id}")).status_code == 204
        assert (await client.delete(f"/api/saved/{output_id}")).status_code == 404
        assert (await client.get(f"/api/saved/{output_id}")).status_code == 404
        assert [row["id"] for row in (await client.get("/api/saved")).json()] == [sibling.id]
        assert (await store.get_shown_page(page.id)).html == "<p>v1</p>"
        assert (await store.get_thread(thread.id)).id == thread.id
        revisions = await store._all("SELECT output_id FROM saved_output_revisions", ())
        assert [r["output_id"] for r in revisions] == [sibling.id]
