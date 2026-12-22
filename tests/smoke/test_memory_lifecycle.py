"""The life of the notes (item 584), in the real runtime: the store's upkeep empties the trash of what stayed in it for
its days and of nothing else, a note the owner saved or pinned and a merge made earlier are left alone. The API then
lists the proposals, forgets and keeps by the ids the page names, restores from the trash and takes the merge back.

No model service is used; a stub is the embedding service."""

import asyncio
import dataclasses
import math
import sqlite3
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
import pytest
import pytest_asyncio
from old_merges import old_merge

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.core.paths import db_path
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.memory.ranking import Vector
from dotagent.memory.service import (
    REST_TAG,
    MemoryIndex,
    rewrite_memory_note,
    save_memory,
)
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.store.db import Store
from dotagent.store.maintenance import maintain_store
from dotagent.store.models import MemoryRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "memory-lifecycle-token"
PORT: int = 18768
DAY_S: float = 86400.0
TWIN: str = "pdftotext keeps the columns of a table only with the -layout flag."
OTHER: str = "Use pdftotext with -layout when a table must keep its columns."
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


def _unit(angle: float) -> Vector:
    return (math.cos(angle), math.sin(angle))


class _Embedder:
    """The embedding service: each text where the test placed it, any other far away."""

    def __init__(self) -> None:
        self.places: dict[str, Vector] = {}

    @property
    def model(self) -> str:
        return "stub"

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        return [self.places.setdefault(text, _unit(1.0 + 0.7 * len(self.places))) for text in texts]

    async def aclose(self) -> None:
        return None


@dataclass(frozen=True)
class Home:
    runtime: Runtime
    manager: RunManager
    embedder: _Embedder


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _home(login_env: dict[str, str], turns: Sequence[ScriptedTurn]) -> AsyncIterator[Home]:
    """An eval run's configuration with the scripted model as the main model, whose runtime remembers by a stub
    embedding service (the eval configuration has the embeddings off)."""
    with scratch_home() as home, eval_environment(home, {}):
        config: AppConfig = eval_config(load_default_config())
        config = config.model_copy(update={"models": config.models.model_copy(update={"main": SCRIPTED_MODEL})})
        opened: Runtime = await open_runtime(config, login_env)
        try:
            await opened.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
            embedder: _Embedder = _Embedder()
            runtime: Runtime = dataclasses.replace(
                opened, memory=MemoryIndex(store=opened.store, embedder=embedder, config=opened.config.memory)
            )
            manager: RunManager = RunManager(runtime)
            try:
                yield Home(runtime=runtime, manager=manager, embedder=embedder)
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(opened)


@asynccontextmanager
async def _client(home: Home) -> AsyncIterator[httpx.AsyncClient]:
    context: ServerContext = ServerContext(
        runtime=home.runtime,
        manager=home.manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=PORT,
        started_at=time.time(),
        stopping=asyncio.Event(),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(context)),
        base_url=f"http://127.0.0.1:{PORT}",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        yield client


def _age(memory_id: str, *, created: float, used: float | None = None) -> None:
    """Make a note look as if an older daemon had written it and a run last used it at ``used``."""
    connection: sqlite3.Connection = sqlite3.connect(db_path())
    try:
        connection.execute(
            "UPDATE memories SET created_at = ?, updated_at = ?, last_used_at = ? WHERE id = ?",
            (created, created, used, memory_id),
        )
        connection.commit()
    finally:
        connection.close()


async def test_the_upkeep_empties_the_trash_of_what_stayed_its_days_and_the_api_forgets_restores_and_unmerges(
    login_env: dict[str, str],
) -> None:
    async with _home(login_env, []) as home:
        store: Store = home.runtime.store
        now: float = time.time()
        # Two notes that say the same in other words, merged earlier, one the owner wrote and one pinned, both old and
        # unused, an old note that rested long ago and one that rested for a few days.
        first = await store.add_memory(TWIN, ("pdf",), "run_1", None, None, False)
        second = await store.add_memory(OTHER, ("tables",), "run_2", None, None, False)
        merged: MemoryRecord = await old_merge(store, [first.id, second.id], second.id, REST_TAG, now)
        saved = await store.add_memory("Pdftotext with -layout, saved.", (), None, None, None, False)
        pinned = await store.add_memory("A pinned note about -layout and pdftotext.", (), "run_4", None, None, False)
        await store.set_memory_pin(pinned.id, now)
        for stale in (saved, pinned):
            _age(stale.id, created=now - 400 * DAY_S)
        long_rested = await store.add_memory("A note nobody read for a year.", (REST_TAG,), "run_5", None, None, False)
        _age(long_rested.id, created=now - 400 * DAY_S)
        recent_rest = await store.add_memory("A note that rested a week ago.", (), "run_6", None, None, False)
        await store.rest_memory(recent_rest.id, (REST_TAG,), now - 7 * DAY_S)
        forgotten_long_ago = await store.add_memory("Forgotten a month ago.", (), "run_7", None, None, False)
        forgotten_lately = await store.add_memory("Forgotten last week.", (), "run_8", None, None, False)
        await store.trash_memory(forgotten_long_ago.id, now - 31 * DAY_S)
        await store.trash_memory(forgotten_lately.id, now - 7 * DAY_S)
        before: int = await store.count_memories()

        await maintain_store(store, home.runtime.memory, now)

        # The upkeep forgot nothing: the notes are the ones there were; the trash lost the note that had waited its days
        # and kept the other.
        assert await store.count_memories() == before
        assert {found.record.id for found in await store.trashed_memories(10)} == {forgotten_lately.id}
        for source in (first, second):
            held: MemoryRecord = await store.get_memory(source.id)
            assert held.merged_into == merged.id and REST_TAG in held.tags and held.content == source.content
        # The notes the owner saved and pinned are as they were, though old and unused.
        for kept in (saved, pinned):
            held = await store.get_memory(kept.id)
            assert REST_TAG not in held.tags and held.merged_into is None

        async with _client(home) as client:
            proposed = await client.get("/api/memories/proposals")
            assert proposed.status_code == 200, proposed.text
            body = proposed.json()
            assert (body["forget_after_days"], body["trash_days"]) == (90, 30)
            assert [item["record"]["id"] for item in body["items"]] == [long_rested.id]
            # The press names the ids the page showed: this one, and one that is not proposed.
            forgot = await client.post("/api/memories/proposals/forget", json={"ids": [long_rested.id, recent_rest.id]})
            assert forgot.status_code == 200, forgot.text
            assert [note["id"] for note in forgot.json()["done"]] == [long_rested.id]
            assert forgot.json()["skipped"] == [recent_rest.id]
            trash = await client.get("/api/memories/trash")
            assert {item["record"]["id"] for item in trash.json()["items"]} == {long_rested.id, forgotten_lately.id}
            # The trash says how many notes it holds in all, as it lists the newest 200 at most.
            assert trash.json()["total"] == 2 and trash.json()["trash_days"] == 30
            restored = await client.post(f"/api/memories/trash/{long_rested.id}/restore")
            assert restored.status_code == 200 and REST_TAG not in restored.json()["tags"]
            # The merge is taken back: its sources wake apart, the merged note waits in the trash.
            undone = await client.post(f"/api/memories/{merged.id}/unmerge")
            assert undone.status_code == 200, undone.text
            assert {note["id"] for note in undone.json()["woken"]} == {first.id, second.id}
            missing = await client.get(f"/api/memories/{merged.id}")
            assert missing.status_code == 404
            # Delete for good is the owner's press too, and only for a note in the trash.
            deleted = await client.delete(f"/api/memories/trash/{forgotten_lately.id}")
            assert deleted.status_code == 200 and forgotten_lately.id not in {
                item["record"]["id"] for item in deleted.json()["items"]
            }
            again = await client.delete(f"/api/memories/trash/{forgotten_lately.id}")
            assert again.status_code == 404
            # A pin through the API, and the order of the list.
            pin = await client.put(f"/api/memories/{recent_rest.id}/pin", json={"pinned": True})
            assert pin.status_code == 200 and pin.json()["pinned_at"] is not None and REST_TAG not in pin.json()["tags"]
            listed = await client.get("/api/memories", params={"order": "least_used", "limit": 3})
            assert listed.status_code == 200 and len(listed.json()["items"]) == 3
            refused = await client.get("/api/memories", params={"order": "sideways"})
            assert refused.status_code == 422


async def test_the_owner_takes_or_drops_a_change_a_run_proposed_for_their_note(login_env: dict[str, str]) -> None:
    """Audit 2026-11-24, D1: a run's rewrite of the owner's note waits under Changes tasks proposed; the API lists it,
    refuses a decision on a proposal it did not show, takes one as the owner's words and drops another."""
    async with _home(login_env, []) as home:
        index: MemoryIndex = home.runtime.memory
        kept: MemoryRecord = (
            await save_memory(index, "Dot answers in Turkish.", ["core"], None, None, None, False)
        ).record
        dropped: MemoryRecord = (await save_memory(index, "Dot keeps going.", ["core"], None, None, None, False)).record
        await rewrite_memory_note(
            index, kept.id, "Dot answers in Turkish, briefly.", ["core"], "run_a", True, None, None
        )
        await rewrite_memory_note(index, dropped.id, "Dot stops at once.", ["core"], "run_b", False, None, None)
        async with _client(home) as client:
            listed = await client.get("/api/memories/proposed")
            assert listed.status_code == 200, listed.text
            proposals: dict[str, float] = {note["id"]: note["proposed"]["at"] for note in listed.json()}
            assert set(proposals) == {kept.id, dropped.id}
            stale = await client.post(f"/api/memories/{kept.id}/proposal/take", json={"at": proposals[kept.id] - 1})
            assert stale.status_code == 409, stale.text
            taken = await client.post(f"/api/memories/{kept.id}/proposal/take", json={"at": proposals[kept.id]})
            assert taken.status_code == 200, taken.text
            assert (taken.json()["content"], taken.json()["tainted"], taken.json()["proposed"]) == (
                "Dot answers in Turkish, briefly.",
                False,
                None,
            )
            gone = await client.post(f"/api/memories/{dropped.id}/proposal/drop", json={"at": proposals[dropped.id]})
            assert gone.status_code == 200, gone.text
            assert (gone.json()["content"], gone.json()["proposed"]) == ("Dot keeps going.", None)
            assert (await client.get("/api/memories/proposed")).json() == []
