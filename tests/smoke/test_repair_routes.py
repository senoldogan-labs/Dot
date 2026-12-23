"""The routes of Settings › Problems (items 919-921, 2727, 3882), held to the API alone: the book of Dot's own problems
as it is answered, and a look at Dot's record made by hand, with what refuses it and what a failed one leaves."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.errors import StoreError
from dotagent.core.paths import failsafe_path
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.repair.problems import BOOK_KEY, EMPTY_BOOK, Book, Sighting, read_book, with_sightings
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler import runner
from dotagent.scheduler.runner import Scheduler
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext

pytestmark = pytest.mark.asyncio

TOKEN: str = "repair-routes-token"
PORT: int = 8765
NOW: float = 1_790_000_000.0


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path: Path = tmp_path / "home"
    path.mkdir()
    (path / "config.toml").write_text(
        f'[models]\nmain = "{SCRIPTED_MODEL}"\n\n[store]\nmin_free_gb = 0\n\n'
        '[repair]\ntime = "04:15"\nleast_seen = 3\n',
        encoding="utf-8",
    )
    return path


@pytest_asyncio.fixture
async def runtime(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Runtime]:
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)


@asynccontextmanager
async def _client(
    runtime: Runtime, manager: RunManager, scheduler: Scheduler | None
) -> AsyncIterator[httpx.AsyncClient]:
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=scheduler,
        token=TOKEN,
        host="127.0.0.1",
        port=PORT,
        started_at=NOW,
        stopping=asyncio.Event(),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(context)),
        base_url=f"http://127.0.0.1:{PORT}",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as http:
        yield http


@pytest_asyncio.fixture
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture
async def client(runtime: Runtime, manager: RunManager) -> AsyncIterator[httpx.AsyncClient]:
    async with _client(runtime, manager, Scheduler(runtime, manager)) as http:
        yield http


def _seen(words: str, evidence: str, at: float) -> Sighting:
    return Sighting(kind="tool_error", words=words, evidence=evidence, at=at)


def _book() -> Book:
    """Three problems: one seen three times and settled since, one seen twice, and a newer one seen once."""
    book: Book = with_sightings(
        EMPTY_BOOK,
        [
            _seen("golf: broke", "golf 1", NOW - 90),
            _seen("golf: broke", "golf 2", NOW - 80),
            _seen("golf: broke", "golf 3", NOW - 70),
            _seen("alpha: broke", "alpha 1", NOW - 60),
            _seen("alpha: broke", "alpha 2", NOW - 50),
            _seen("bravo: broke", "bravo 1", NOW - 10),
        ],
        NOW,
        0.0,
    )
    return book.model_copy(
        update={
            "problems": tuple(
                problem.model_copy(update={"status": "fixed", "note": "A fix is in."})
                if problem.count == 3
                else problem
                for problem in book.problems
            )
        }
    )


async def test_the_book_is_answered_open_problems_first_and_the_most_seen_of_them_first(
    client: httpx.AsyncClient, runtime: Runtime
) -> None:
    empty: JsonObject = (await client.get("/api/repair")).json()
    assert empty == {"time": "04:15", "least_seen": 3, "looked_at": None, "problems": []}
    await runtime.store.kv_set(BOOK_KEY, _book().model_dump_json())
    answer: httpx.Response = await client.get("/api/repair")
    assert answer.status_code == 200, answer.text
    assert answer.json()["looked_at"] == NOW
    problems: list[JsonObject] = answer.json()["problems"]
    assert [(one["title"], one["count"], one["open"]) for one in problems] == [
        ("alpha: broke", 2, True),
        ("bravo: broke", 1, True),
        ("golf: broke", 3, False),
    ]
    assert (problems[0]["first_at"], problems[0]["last_at"]) == (NOW - 60, NOW - 50)
    assert "alpha 2" in str(problems[0]["evidence"])
    assert problems[2]["note"] == "A fix is in."


async def test_a_look_by_hand_reads_the_record_and_answers_with_the_book(
    client: httpx.AsyncClient, runtime: Runtime
) -> None:
    looked: httpx.Response = await client.post("/api/repair/look")
    assert looked.status_code == 200, looked.text
    kept: Book = read_book(await runtime.store.kv_get(BOOK_KEY))
    assert kept.looked_at is not None and looked.json()["looked_at"] == kept.looked_at
    assert (await client.get("/api/repair")).json() == looked.json()


async def test_no_look_is_made_without_a_scheduler_or_while_the_emergency_stop_is_engaged(
    client: httpx.AsyncClient, runtime: Runtime, manager: RunManager
) -> None:
    async with _client(runtime, manager, None) as unscheduled:
        refused: httpx.Response = await unscheduled.post("/api/repair/look")
        assert refused.status_code == 409 and "schedules nothing" in refused.text, refused.text
    await asyncio.to_thread(failsafe_path().touch)
    stopped: httpx.Response = await client.post("/api/repair/look")
    assert stopped.status_code == 409 and "emergency stop" in stopped.text, stopped.text
    assert await runtime.store.kv_get(BOOK_KEY) is None
    await asyncio.to_thread(failsafe_path().unlink)
    assert (await client.post("/api/repair/look")).status_code == 200


async def test_a_look_that_fails_is_answered_as_a_failure_and_leaves_the_book(
    client: httpx.AsyncClient, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    before: str = _book().model_dump_json()
    await runtime.store.kv_set(BOOK_KEY, before)

    async def fails(_runtime: Runtime, _now: float, _running_since: float) -> Book:
        raise StoreError("the record could not be read", {})

    monkeypatch.setattr(runner, "look", fails)
    failed: httpx.Response = await client.post("/api/repair/look")
    assert failed.status_code == 500 and "the daemon's log says why" in failed.text, failed.text
    assert await runtime.store.kv_get(BOOK_KEY) == before
