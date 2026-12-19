"""The list of standing orders (item 2846): what each kind of row says, and that the route answers the same rows
to the owner and to a phone's key."""

from collections.abc import AsyncIterator, MutableMapping
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from starlette.types import ASGIApp, Receive, Scope, Send

from dotagent.config import load_default_config
from dotagent.proactive.standing import StandingOrder, standing_orders
from dotagent.proactive.watchers import WatcherRecord, WatcherRequest, add_watcher
from dotagent.scheduler.loops import LOOP_PREFIX
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule
from dotagent.server.context import ServerContext
from dotagent.server.guard import PHONE_STATE
from dotagent.server.routes_proactive import standing_orders_router
from dotagent.store.db import Store
from dotagent.store.models import AgentRecord, ScheduleRecord

NOW: float = 1_800_000_000.0


async def _schedule(store: Store, name: str, cron: str = "0 8 * * *") -> ScheduleRecord:
    return await create_schedule(
        store,
        load_default_config().scheduler,
        ZoneInfo("UTC"),
        ScheduleRequest(name=name, goal="Do it.", cron=cron, at=None, mode="task", options=UNSET_OPTIONS),
        NOW,
        None,
    )


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    opened: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield opened
    finally:
        await opened.close()


async def test_each_kind_of_schedule_says_what_sets_it_off_and_what_it_does(store: Store) -> None:
    plain: ScheduleRecord = await _schedule(store, "Digest")
    loop: ScheduleRecord = await _schedule(store, f"{LOOP_PREFIX}check the build", "*/30 * * * *")
    brief: ScheduleRecord = await _schedule(store, "Morning brief")
    checkin: ScheduleRecord = await _schedule(store, "Evening check-in")
    pages: ScheduleRecord = (await _schedule(store, "Jobs")).model_copy(
        update={"options": UNSET_OPTIONS.model_copy(update={"watch": ("https://example.com/jobs", "mail")})}
    )
    mail: ScheduleRecord = (await _schedule(store, "Inbox")).model_copy(
        update={"options": UNSET_OPTIONS.model_copy(update={"watch": ("mail",)})}
    )
    check: ScheduleRecord = (await _schedule(store, "Disk")).model_copy(
        update={"options": UNSET_OPTIONS.model_copy(update={"precheck": "disk.sh"})}
    )
    bot: AgentRecord = await store.create_agent("Triage", "Triages", "", None, "ask", (), None, None)
    run_as: ScheduleRecord = (await _schedule(store, "Triage mail")).model_copy(
        update={"options": UNSET_OPTIONS.model_copy(update={"agent_id": bot.id})}
    )
    rows: dict[str, StandingOrder] = {
        row.name: row
        for row in standing_orders(
            [plain, loop, brief, checkin, pages, mail, check, run_as], [bot], brief.id, checkin.id, []
        )
    }
    assert [(row.kind, row.trigger, row.action) for row in (rows["Digest"], rows["Morning brief"])] == [
        ("schedule", "time", "run"),
        ("brief", "time", "tell"),
    ]
    assert (rows["Evening check-in"].kind, rows["Evening check-in"].action) == ("checkin", "tell")
    assert rows[f"{LOOP_PREFIX}check the build"].kind == "loop"
    assert rows["Digest"].cron == "0 8 * * *"
    assert rows["Digest"].next_at is not None
    assert (rows["Jobs"].trigger, rows["Inbox"].trigger, rows["Disk"].trigger) == ("web_change", "mail", "check")
    assert (rows["Triage mail"].bot, rows["Digest"].bot) == ("Triage", None)


async def test_a_paused_and_a_failing_schedule_say_so(store: Store) -> None:
    record: ScheduleRecord = await _schedule(store, "Digest")
    paused: ScheduleRecord = record.model_copy(update={"enabled": False, "last_status": "switched off after failures"})
    failing: ScheduleRecord = record.model_copy(update={"runs_failed_in_row": 2, "last_status": "failed"})
    (off,) = standing_orders([paused], [], None, None, [])
    (bad,) = standing_orders([failing], [], None, None, [])
    assert (off.state, off.next_at, off.note) == ("paused", None, "switched off after failures")
    assert (bad.state, bad.note) == ("failing", "failed")


async def test_a_watcher_is_a_row_with_its_looks(store: Store) -> None:
    made: WatcherRecord = await add_watcher(
        store,
        WatcherRequest(name="Landlord", kind="mail", account="me@example.com", words="the landlord", minutes=5),
        NOW,
    )
    (row,) = standing_orders([], [], None, None, [made])
    assert (row.kind, row.trigger, row.action, row.minutes, row.state) == ("watcher", "mail", "tell", 5, "on")
    failed: WatcherRecord = made.model_copy(update={"state": made.state.model_copy(update={"error": "no token"})})
    off: WatcherRecord = made.model_copy(update={"enabled": False})
    assert [r.state for r in standing_orders([], [], None, None, [failed, off])] == ["failing", "paused"]


class _AsPhone:
    """Marks every request as one a phone's key let in, as the guard does."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: ASGIApp = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        state: MutableMapping[str, Any] = scope.setdefault("state", {})
        state[PHONE_STATE] = "phone-1"
        await self.app(scope, receive, send)


async def test_the_route_answers_the_same_rows_to_a_phone(store: Store) -> None:
    await _schedule(store, "Build")
    ctx: ServerContext = cast(ServerContext, _Context(store))
    mac: FastAPI = FastAPI()
    mac.include_router(standing_orders_router(ctx))
    phone: FastAPI = FastAPI()
    phone.include_router(standing_orders_router(ctx))
    phone.add_middleware(_AsPhone)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mac), base_url="http://dot") as client:
        owners: httpx.Response = await client.get("/api/standing-orders")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=phone), base_url="http://dot") as client:
        phones: httpx.Response = await client.get("/api/standing-orders")
    assert owners.status_code == phones.status_code == 200
    assert [row["kind"] for row in owners.json()] == ["schedule"]
    assert phones.json() == owners.json()


class _Runtime:
    def __init__(self, store: Store) -> None:
        self.store: Store = store


class _Context:
    def __init__(self, store: Store) -> None:
        self.runtime: _Runtime = _Runtime(store)
