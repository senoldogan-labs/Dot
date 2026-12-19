"""An escalated work order answered by the owner (item 3047), through the API on a real runtime: the answer sends
it back to the lead's review with the owner's words, dropping cancels it, and one that waits in review past its
timeout goes to the owner instead of waiting for a lead that never judges it."""

import asyncio
import secrets
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.store.models import AgentRecord, WorkOrderRecord

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = secrets.token_urlsafe(24)
PORT: int = 18792


@pytest_asyncio.fixture(loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[models]\nmain = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false\n', encoding="utf-8"
    )
    monkeypatch.setenv("DOT_HOME", str(home))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)


@pytest_asyncio.fixture(loop_scope="module")
async def client(runtime: Runtime) -> AsyncIterator[httpx.AsyncClient]:
    manager: RunManager = RunManager(runtime)
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=PORT,
        started_at=time.time(),
        stopping=asyncio.Event(),
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(context)),
            base_url=f"http://127.0.0.1:{PORT}",
            headers={"Authorization": f"Bearer {TOKEN}"},
        ) as opened:
            yield opened
    finally:
        await manager.shutdown()


async def _escalated(runtime: Runtime, title: str) -> WorkOrderRecord:
    store = runtime.store
    agent: AgentRecord = await store.create_agent("Scout", "Reads and reports", "", None, None, (), None, None, "")
    order: WorkOrderRecord = await store.add_work_order(
        agent.id, title, "Brief.", "Done means checked.", None, None, None, False
    )
    await store.move_work_order(order.id, "working", ("assigned",), new_run="run_x")
    await store.move_work_order(order.id, "in_review", ("working",), note="attempt 1 ended as done")
    moved: WorkOrderRecord | None = await store.move_work_order(
        order.id, "escalated", ("in_review",), note="the lead asks the owner: which one?"
    )
    assert moved is not None
    return moved


async def test_the_owner_answers_an_escalated_order_through_the_api(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    order: WorkOrderRecord = await _escalated(runtime, "Pick a supplier")
    empty: httpx.Response = await client.post(f"/api/work-orders/{order.id}/answer", json={"answer": "  "})
    assert empty.status_code == 422, empty.text
    answered: httpx.Response = await client.post(
        f"/api/work-orders/{order.id}/answer", json={"answer": "The cheaper one, if it ships this week."}
    )
    assert answered.status_code == 200, answered.text
    assert answered.json()["status"] == "in_review"
    assert "the owner answered: The cheaper one" in answered.json()["note"]
    again: httpx.Response = await client.post(f"/api/work-orders/{order.id}/answer", json={"answer": "Again."})
    assert again.status_code == 422, again.text
    gone: httpx.Response = await client.post("/api/work-orders/no-such-order/answer", json={"answer": "Yes."})
    assert gone.status_code == 404, gone.text


async def test_an_order_in_review_past_its_timeout_goes_to_the_owner_and_can_be_dropped(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    store = runtime.store
    agent: AgentRecord = await store.create_agent("Checker", "Checks", "", None, None, (), None, None, "")
    order: WorkOrderRecord = await store.add_work_order(
        agent.id, "Check the export", "Brief.", "Done means checked.", None, None, None, False
    )
    await store.move_work_order(order.id, "working", ("assigned",), new_run="run_y")
    waiting: WorkOrderRecord | None = await store.move_work_order(
        order.id, "in_review", ("working",), note="attempt 1 ended as done"
    )
    assert waiting is not None
    manager: RunManager = RunManager(runtime)
    try:
        await manager.desk.follow_up(waiting.updated_at + 3599.0, 3600.0)
        assert (await store.get_work_order(order.id)).status == "in_review"
        await manager.desk.follow_up(waiting.updated_at + 3600.0, 3600.0)
    finally:
        await manager.shutdown()
    escalated: WorkOrderRecord = await store.get_work_order(order.id)
    assert escalated.status == "escalated" and "waited in review past its time" in escalated.note
    dropped: httpx.Response = await client.post(f"/api/work-orders/{order.id}/answer", json={"drop": True})
    assert dropped.status_code == 200, dropped.text
    assert dropped.json()["status"] == "cancelled"
