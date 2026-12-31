"""Work a run writes down to start later keeps the mark of a page its chat read (item 4267).

The owner's next message clears a run's taint, not the page's words, which the chat's history keeps. A schedule, a
work order and a thing on Dot's list written in such a chat, by a run that itself read nothing, used to start later
unmarked, as if the owner had written them. Each case below is that run (its own ever-mark false, its chat's line
marked) beside the same call in a chat that read nothing, which stays clean. A memory note is
not here: it goes by what its own run read, as before, so that the owner's "remember this" in a chat that once read a
page is still saved by itself (item 4266).
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest

from dotagent.proactive.todos import set_initiative
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.tools import schedule as schedule_module
from dotagent.tools import work_orders as work_orders_module
from dotagent.tools.base import ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.schedule import CreateArgs, _change_tool, _run_create
from dotagent.tools.todos import TODO_TOOL, build_todo_tools
from dotagent.tools.work_orders import build_work_order_tools

_ZONE: ZoneInfo = ZoneInfo("Europe/Berlin")


def _context(store: Any, **runtime: Any) -> ToolContext:
    return ToolContext(
        runtime=cast(Any, SimpleNamespace(store=store, **runtime)),
        browser=cast(Any, None),
        run_id="run_test",
        agent_id=None,
        thread_id="thread_test",
        mode="task",
        approvals="auto",
        questions="leave",
        workspace=Path("/tmp"),
        gate=cast(Any, SimpleNamespace(lasting=lambda: ())),
        cancel=asyncio.Event(),
        output_chars=4000,
        facts=cast(Any, lambda: None),
        ever_tainted=lambda: False,
    )


class _ScheduleStore:
    """The store a schedule call reads: one run, no choices kept, and whether its line read a page."""

    def __init__(self, line: bool, record: SimpleNamespace | None = None) -> None:
        self.line = line
        self.record = record

    async def line_ever_tainted(self, _run_id: str) -> bool:
        return self.line

    async def get_run(self, _run_id: str) -> SimpleNamespace:
        return SimpleNamespace(
            source="ui",
            parent_run_id=None,
            thread_id="thread_test",
            mode="task",
            model="ollama:m",
            effort=None,
            speed=None,
            approvals="auto",
            goal_mode=None,
            agent_id=None,
        )

    async def chat_choices(self, _thread_id: str) -> None:
        return None

    async def events_of_kind(self, _run_id: str, _kind: str, _limit: int) -> list[Any]:
        return []

    async def get_schedule(self, _schedule_id: str) -> SimpleNamespace:
        assert self.record is not None
        return self.record


@pytest.mark.parametrize("line", [True, False], ids=["the chat read a page", "the chat read nothing"])
async def test_a_schedule_made_after_a_page_fires_marked(line: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its firings then start tainted: what reaches other people or lasts asks first, in ask and auto; in yolo and
    free the main model checks it and nobody is asked."""
    made: dict[str, Any] = {}

    async def create_schedule(_store: Any, _config: Any, _zone: Any, request: Any, _now: float, _chat: str) -> Any:
        made["request"] = request
        return SimpleNamespace(id="sch_test", name="Price", cron="0 9 * * *", run_at=None)

    async def told(_bus: Any) -> None:
        return None

    async def emit(*_args: Any) -> None:
        return None

    monkeypatch.setattr(schedule_module, "create_schedule", create_schedule)
    monkeypatch.setattr(schedule_module, "tell_schedules_changed", told)
    monkeypatch.setattr(schedule_module, "created_reply", lambda _record, _zone, is_command: "Scheduled.")
    ctx: ToolContext = _context(
        _ScheduleStore(line),
        schedule_zone=_ZONE,
        config=SimpleNamespace(scheduler=SimpleNamespace(), shell=SimpleNamespace()),
        bus=SimpleNamespace(emit=emit),
    )
    args: CreateArgs = CreateArgs.model_validate(
        {"name": "Price", "goal": "Tell me when the price falls below 90.", "cron": "0 9 * * *"}
    )
    result: ToolResult = await _run_create(args, ctx)
    assert not result.is_error, result.text
    assert made["request"].options.from_outside is line


@pytest.mark.parametrize(
    ("line", "was", "marked"),
    [(True, False, True), (False, False, False), (False, True, True)],
    ids=["the chat read a page", "the chat read nothing", "already marked, a clean chat does not clear it"],
)
async def test_a_schedule_edit_sets_the_mark_and_never_clears_it(
    line: bool, was: bool, marked: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Watching sources set from such a chat mark every firing as a schedule made there is marked; an edit from a
    clean chat leaves a mark that stands."""
    record: SimpleNamespace = SimpleNamespace(
        id="sch_1a2b3c4d5e",
        name="Price",
        goal="Tell me when the price falls below 90.",
        cron="0 9 * * *",
        mode="task",
        enabled=True,
        options=UNSET_OPTIONS.model_copy(update={"watch": (), "precheck": None, "from_outside": was}),
    )
    edited: dict[str, Any] = {}

    async def edit_schedule(
        _store: Any, _config: Any, _zone: Any, _id: str, plan: Any, _enabled: bool, _now: float
    ) -> Any:
        edited["plan"] = plan
        return record

    async def told(_bus: Any) -> None:
        return None

    async def zone_of(_options: Any, zone: ZoneInfo) -> ZoneInfo:
        return zone

    monkeypatch.setattr(schedule_module, "edit_schedule", edit_schedule)
    monkeypatch.setattr(schedule_module, "schedule_revision", lambda _record: "as read")
    monkeypatch.setattr(schedule_module, "tell_schedules_changed", told)
    monkeypatch.setattr(schedule_module, "schedule_zone", zone_of)
    monkeypatch.setattr(schedule_module, "render_schedule", lambda _record, _zone: "Price")
    ctx: ToolContext = _context(
        _ScheduleStore(line, record),
        schedule_zone=_ZONE,
        config=SimpleNamespace(scheduler=SimpleNamespace(min_interval_s=300), policy=SimpleNamespace(approvals="ask")),
        approvals=SimpleNamespace(free=False),
        bus=SimpleNamespace(),
    )
    tool = _change_tool()
    prepared = await tool.prepare({"schedule_id": record.id, "watch": ["mail"]}, ctx)
    result: ToolResult = await prepared.run(ctx)
    assert not result.is_error, result.text
    assert edited["plan"].options.from_outside is marked


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    opened: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield opened
    finally:
        await opened.close()


@pytest.mark.parametrize("line", [True, False], ids=["the chat read a page", "the chat read nothing"])
async def test_a_thing_put_on_dots_list_after_a_page_is_done_marked(store: Store, line: bool) -> None:
    """The run Dot's initiative does it with then starts tainted, as one the page's words started."""
    await set_initiative(store, True)
    chat: ThreadRecord = await store.create_thread("t", "test")
    reader: RunRecord = await store.create_run(
        chat.id, "goal", "task", "ollama:m", None, "test", None, "standard", None, "ask", False, None, None
    )
    if line:
        await store.add_event(reader.id, "tool_result", {"tool": "web_fetch", "ok": True, "tainted": True})
    later: RunRecord = await store.create_run(
        chat.id, "go on", "task", "ollama:m", None, "test", None, "standard", None, "ask", False, None, None
    )
    ctx: ToolContext = _context(store, memory=SimpleNamespace(embedder=None))
    ctx = ToolContext(
        runtime=ctx.runtime,
        browser=ctx.browser,
        run_id=later.id,
        agent_id=None,
        thread_id=chat.id,
        mode="task",
        approvals="auto",
        questions="leave",
        workspace=Path("/tmp"),
        gate=ctx.gate,
        cancel=asyncio.Event(),
        output_chars=4000,
        facts=ctx.facts,
        ever_tainted=lambda: False,
    )
    tool = next(one for one in build_todo_tools() if one.spec.name == TODO_TOOL)
    prepared = await tool.prepare(
        {"action": "add", "title": "Tidy the downloads folder", "why": "It is full of old installers"}, ctx
    )
    result: ToolResult = await prepared.run(ctx)
    assert not result.is_error, result.text
    [todo] = await store.list_todos(("open",), 10)
    assert todo.tainted is line


class _Desk:
    """The work desk, keeping what assign and review handed it."""

    def __init__(self, order: Any) -> None:
        self._order: Any = order
        self.seen: list[tuple[Any, ...]] = []

    async def assign(self, *args: Any) -> Any:
        self.seen.append(args)
        return self._order

    async def review(self, *args: Any) -> str:
        self.seen.append(args)
        return "Returned."


@pytest.mark.parametrize("line", [True, False], ids=["the chat read a page", "the chat read nothing"])
async def test_a_work_order_handed_out_or_judged_after_a_page_starts_marked(
    line: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The member's attempt and the lead's wake then start tainted, as work the page's words started."""
    monkeypatch.setattr(work_orders_module, "known_secrets", lambda filled: ())
    lead: SimpleNamespace = SimpleNamespace(agent_id=None)
    agent: SimpleNamespace = SimpleNamespace(id="agt_scout", name="Scout")
    order: SimpleNamespace = SimpleNamespace(id="wo_1", due_at=None, tainted=False)
    desk: _Desk = _Desk(order)

    class _Store:
        async def get_run(self, _run_id: str) -> SimpleNamespace:
            return lead

        async def list_agents(self) -> list[SimpleNamespace]:
            return [agent]

        async def get_work_order(self, _order_id: str) -> SimpleNamespace:
            return order

        async def line_ever_tainted(self, _run_id: str) -> bool:
            return line

    ctx: ToolContext = _context(_Store())
    ctx = ToolContext(
        runtime=ctx.runtime,
        browser=ctx.browser,
        run_id=ctx.run_id,
        agent_id=None,
        thread_id=ctx.thread_id,
        mode="chat",
        approvals="auto",
        questions="leave",
        workspace=Path("/tmp"),
        gate=ctx.gate,
        cancel=asyncio.Event(),
        output_chars=4000,
        facts=ctx.facts,
        spawner=cast(Any, SimpleNamespace(answers_reach_runs=True, desk=desk)),
        ever_tainted=lambda: False,
    )
    tools: dict[str, Any] = {tool.spec.name: tool for tool in build_work_order_tools()}
    calls: list[tuple[str, dict[str, Any]]] = [
        (
            "assign_work",
            {
                "agent": "Scout",
                "title": "Check the export",
                "brief": "Find why it fails.",
                "acceptance": "A line number.",
            },
        ),
        ("review_work", {"order": "wo_1", "verdict": "return", "notes": "Look again at the export."}),
    ]
    for name, arguments in calls:
        prepared = await tools[name].prepare(arguments, ctx)
        result: ToolResult = await prepared.run(ctx)
        assert not result.is_error, result.text
    assert [args[-1] for args in desk.seen] == [line, line]


async def test_accepting_a_clean_order_after_a_page_does_not_mark_the_lead(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4267, mend 1: the verdict marks the order (its note is read back later), but the result the lead reads
    goes by what the order held before the verdict and by the lead run's own mark. A clean run in a chat that once
    read a page does not taint itself by accepting a clean order. The order is a real one in the store, and the desk
    stand-in moves it as the real desk does, so the mark the verdict writes is there to be read back."""
    monkeypatch.setattr(work_orders_module, "known_secrets", lambda filled: ())
    chat: ThreadRecord = await store.create_thread("t", "test")
    reader: RunRecord = await store.create_run(
        chat.id, "goal", "task", "ollama:m", None, "test", None, "standard", None, "ask", False, None, None
    )
    await store.add_event(reader.id, "tool_result", {"tool": "web_fetch", "ok": True, "tainted": True})
    later: RunRecord = await store.create_run(
        chat.id, "go on", "task", "ollama:m", None, "test", None, "standard", None, "ask", False, None, None
    )
    agent = await store.create_agent("Scout", "Reads and reports", "", None, None, (), None, None, "")
    order = await store.add_work_order(agent.id, "Check", "Brief.", "Done.", None, later.id, chat.id, False)

    class _MovingDesk:
        async def review(self, *args: Any) -> str:
            await store.move_work_order(order.id, "assigned", ("assigned",), note="Accepted.", tainted=args[-1])
            return "Accepted."

    ctx: ToolContext = _context(store)
    ctx = ToolContext(
        runtime=ctx.runtime,
        browser=ctx.browser,
        run_id=later.id,
        agent_id=None,
        thread_id=chat.id,
        mode="chat",
        approvals="auto",
        questions="leave",
        workspace=Path("/tmp"),
        gate=ctx.gate,
        cancel=asyncio.Event(),
        output_chars=4000,
        facts=ctx.facts,
        spawner=cast(Any, SimpleNamespace(answers_reach_runs=True, desk=_MovingDesk())),
        ever_tainted=lambda: False,
    )
    tool = next(one for one in build_work_order_tools() if one.spec.name == "review_work")
    prepared = await tool.prepare({"order": order.id, "verdict": "accept", "notes": "Enough."}, ctx)
    result: ToolResult = await prepared.run(ctx)
    assert not result.is_error, result.text
    assert (await store.get_work_order(order.id)).tainted
    assert not result.untrusted
