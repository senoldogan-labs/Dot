"""Schedules end to end: the tools the model calls and the scheduler that starts due runs, against the real store.

The runs that firings start use the real local Ollama server and a cloud model; the tests that need it are skipped
when it is not there. The scheduler is driven with explicit clock values where the test has to control time, and with
its own loop where the test is about the loop.
"""

import asyncio
import dataclasses
import os
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
import pytest_asyncio
from ollama_live import live_with
from structlog.testing import capture_logs

from dotagent.agent.manager import RunManager
from dotagent.agent.owner_words import typed_words
from dotagent.agent.verify import new_facts
from dotagent.cli_commands import StatsCommand
from dotagent.cli_stats import cmd_stats
from dotagent.config import AppConfig, ModelsConfig, load_config
from dotagent.core.errors import (
    ConfigError,
    PrecheckError,
    RunConflict,
    StoreError,
    ToolExecutionError,
    ToolInputError,
)
from dotagent.core.paths import checks_dir, db_path, failsafe_path, updates_dir, workspace_dir
from dotagent.core.types import JsonObject
from dotagent.events import SYSTEM_RUN_ID, EventBus, Subscription
from dotagent.llm.main_model import MainModel
from dotagent.llm.types import Effort, Speed
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.plugins import scout_service
from dotagent.plugins.scout_types import ScoutState
from dotagent.policy.chat_permits import key_of_action
from dotagent.policy.types import ActionInfo, ApprovalMode
from dotagent.proactive import BRIEF_KEY
from dotagent.proactive.watchers import WatcherRecord, WatcherRequest, add_watcher, remove_watcher, update_state
from dotagent.repair.problems import BOOK_KEY, Book
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler import SCHEDULE_MISSED_EVENT, SCHEDULE_RUN_ENDED_EVENT, SCHEDULE_SOURCE
from dotagent.scheduler import runner as scheduler_runner
from dotagent.scheduler.failures import (
    SCHEDULE_FAILURES_KEY,
    FiringFailure,
    FiringFailures,
    firing_failure,
    parse_failures,
    record_firing_failure,
)
from dotagent.scheduler.history import Digest
from dotagent.scheduler.metrics import metrics_path
from dotagent.scheduler.plans import (
    UNSET_OPTIONS,
    ScheduleRequest,
    create_schedule,
    create_schedule_off,
    disable_schedule,
    edit_schedule,
    enable_schedule,
    remove_schedule,
    schedule_revision,
)
from dotagent.scheduler.precheck import CheckVerdict
from dotagent.scheduler.recovery import (
    SCHEDULE_RETRIES_KEY,
    PendingRetry,
    queue_stored,
    retries_stored,
)
from dotagent.scheduler.runner import (
    BUSY_STATUS,
    CATCH_UP_GAP_S,
    FAILED_TICKS_TO_END,
    Scheduler,
    caught_up_goal,
    late_goal,
    missed_status,
)
from dotagent.scheduler.timing import format_local, moved_firing, named_zone, next_firing
from dotagent.scheduler.told import SCHEDULES_CHANGED_EVENT
from dotagent.server.daemon import _dot_needs_awake
from dotagent.store.daily import local_day, read_metrics
from dotagent.store.db import Store
from dotagent.store.models import (
    NO_PICKS,
    SPOKEN_EVENT,
    ChatChoices,
    EventRecord,
    OwnerWord,
    RunMade,
    RunMode,
    RunRecord,
    ScheduleOptions,
    ScheduleRecord,
    ThreadRecord,
)
from dotagent.store.stats import StuckWork, collect_stuck
from dotagent.tools import schedule as schedule_tools
from dotagent.tools.base import PreparedCall, ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.registry import tools_for_mode
from dotagent.updates.plan import FIRECRAWL_LOCAL, ProgramCheck
from dotagent.updates.service import Installed, installed_now
from dotagent.updates.state import ProgramRecord, UpdatesState, read_state, state_path, write_state

pytestmark = pytest.mark.asyncio(loop_scope="module")

OLLAMA_ROOT: str = "http://localhost:11434"
MODEL: str = "gpt-oss:20b-cloud"
# The model a schedule picks for itself; the configuration's main model is MODEL, so a run on the wrong one shows.
CHOSEN_REF: str = "ollama:deepseek-v4.1-flash:cloud"
OTHER_ZONE: str = "America/New_York"
GOAL: str = "Reply with the single word pong and nothing else. Do not use any tools."
# What the owner told the run that makes a schedule (``_Recorder``): its schedule's firings carry these words, never the
# goal the run wrote (item 2611).
OWNERS_ASK: str = "Every weekday at nine, summarise the Python news for me."
FINAL_STATUSES: frozenset[str] = frozenset({"done", "blocked", "failed", "cancelled"})
RUN_TIMEOUT_S: float = 180.0


def model_is_listed(name: str) -> bool:
    try:
        answer: httpx.Response = httpx.get(f"{OLLAMA_ROOT}/api/tags", timeout=2.0)
    except httpx.HTTPError:
        return False
    return answer.status_code == 200 and any(model["name"] == name for model in answer.json()["models"])


# Live (item 632): the cloud models answer from off this Mac.
requires_model = live_with(model_is_listed(MODEL), f"needs the local Ollama server with {MODEL}")
requires_chosen = live_with(
    model_is_listed(CHOSEN_REF.split(":", 1)[1]), f"needs the local Ollama server with {CHOSEN_REF}"
)


class _Recorder:
    """Stands in for the run gate: lets every action through."""

    async def authorize(self, info: ActionInfo) -> str:
        return ""

    def add_instruction(self, text: str) -> None:
        return None

    def add_words(self, words: tuple[OwnerWord, ...]) -> None:
        return None

    def lasting(self) -> tuple[OwnerWord, ...]:
        """The owner's words of the run that makes a schedule: its goal, as a message's would be (item 2611)."""
        return typed_words(OWNERS_ASK)


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path: Path = tmp_path_factory.mktemp("home")
    (path / "config.toml").write_text(
        f'[models]\nmain = "ollama:{MODEL}"\n\n[scheduler]\ntick_s = 0.2\n\n[agent]\ngoal_mode = false\n',
        encoding="utf-8",
    )
    return path


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(home: Path) -> AsyncIterator[Runtime]:
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(autouse=True, loop_scope="module")
async def no_schedules(runtime: Runtime) -> None:
    for record in await runtime.store.list_schedules():
        await runtime.store.delete_schedule(record.id)
    # The module reuses one store but drives independent clocks (some go backwards). Each test starts
    # without another test's claimed maintenance slots, just as it starts without its schedules.
    for job in ("plugin_scout", "repair_look", "program_update", "health_report"):
        await runtime.store.kv_delete(f"scheduler.daily.{job}")


@pytest_asyncio.fixture(loop_scope="module")
async def scheduler(runtime: Runtime) -> AsyncIterator[Scheduler]:
    manager: RunManager = RunManager(runtime)
    built: Scheduler = Scheduler(runtime, manager)
    try:
        yield built
    finally:
        await built.stop()
        await manager.shutdown()
        await built.drain()


async def _schedule(runtime: Runtime, request: ScheduleRequest) -> ScheduleRecord:
    return await create_schedule(
        runtime.store, runtime.config.scheduler, runtime.schedule_zone, request, time.time(), None
    )


def _cron(name: str, cron: str) -> ScheduleRequest:
    return ScheduleRequest(name=name, goal=GOAL, cron=cron, at=None, mode="research", options=UNSET_OPTIONS)


def _once(runtime: Runtime, name: str, seconds_ahead: float) -> ScheduleRequest:
    moment: datetime = datetime.fromtimestamp(time.time() + seconds_ahead, tz=runtime.schedule_zone)
    return ScheduleRequest(
        name=name, goal=GOAL, cron=None, at=moment.strftime("%Y-%m-%dT%H:%M:%S"), mode="research", options=UNSET_OPTIONS
    )


async def test_a_schedule_follows_the_mac_to_another_zone_while_dot_runs(
    runtime: Runtime, scheduler: Scheduler, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3689: "at nine" is nine where the Mac is now; a schedule with a zone of its own keeps it."""
    store: Store = runtime.store
    monkeypatch.setenv("TZ", "Europe/Istanbul")
    now: float = time.time()
    await scheduler.tick(now)
    here: ScheduleRecord = await _schedule(runtime, _cron("Morning", "0 9 * * *"))
    own: ScheduleRequest = _cron("Berlin", "0 9 * * *").model_copy(
        update={"options": UNSET_OPTIONS.model_copy(update={"timezone": "Europe/Berlin"})}
    )
    fixed: ScheduleRecord = await _schedule(runtime, own)
    assert _planned(here) == next_firing("0 9 * * *", now, ZoneInfo("Europe/Istanbul"))
    monkeypatch.setenv("TZ", "America/New_York")
    await scheduler.tick(now)
    assert runtime.schedule_zone.key == "America/New_York"
    moved: ScheduleRecord = await store.get_schedule(here.id)
    assert moved.next_run_at == next_firing("0 9 * * *", now, ZoneInfo("America/New_York"))
    assert await store.get_schedule(fixed.id) == fixed
    monkeypatch.undo()
    await scheduler.tick(now)


async def test_a_schedule_whose_time_cannot_be_read_holds_no_other_back_and_the_open_lists_hear_of_the_move(
    runtime: Runtime, scheduler: Scheduler, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Istanbul")
    now: float = time.time()
    await scheduler.tick(now)
    broken: ScheduleRecord = await _schedule(runtime, _cron("Broken", "7 9 * * *"))
    whole: ScheduleRecord = await _schedule(runtime, _cron("Whole", "0 9 * * *"))

    def firing(cron: str, waits_for: float, at: float, before: str, zone: ZoneInfo) -> float | None:
        if cron == broken.cron:
            raise ToolInputError("not a valid cron expression", {"cron": cron})
        return moved_firing(cron, waits_for, at, before, zone)

    monkeypatch.setattr(scheduler_runner, "moved_firing", firing)
    monkeypatch.setenv("TZ", "America/New_York")
    async with runtime.bus.subscribe_kinds(frozenset({SCHEDULES_CHANGED_EVENT})) as told:
        await scheduler.tick(now)
        assert len(told.waiting()) == 1
    moved: ScheduleRecord = await runtime.store.get_schedule(whole.id)
    assert moved.next_run_at == next_firing("0 9 * * *", now, ZoneInfo("America/New_York"))
    assert await runtime.store.get_schedule(broken.id) == broken
    monkeypatch.undo()
    await scheduler.tick(now)


def _planned(record: ScheduleRecord) -> float:
    assert record.next_run_at is not None, record
    return record.next_run_at


async def _runs_in(runtime: Runtime, record: ScheduleRecord) -> list[RunRecord]:
    assert record.thread_id is not None, record
    return await runtime.store.list_runs(20, record.thread_id)


async def _until_over(runtime: Runtime, schedule_id: str) -> ScheduleRecord:
    deadline: float = time.monotonic() + RUN_TIMEOUT_S
    while True:
        record: ScheduleRecord = await runtime.store.get_schedule(schedule_id)
        if record.last_status in FINAL_STATUSES:
            return record
        assert time.monotonic() < deadline, record
        await asyncio.sleep(0.2)


# ------------------------------------------------------------------------------------------ the tools


async def _prepare(
    runtime: Runtime, run: RunRecord, name: str, arguments: JsonObject
) -> tuple[PreparedCall, ToolContext]:
    ctx: ToolContext = ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id=run.id,
        agent_id=run.agent_id,
        thread_id=run.thread_id,
        mode=run.mode,
        approvals=run.approvals,
        questions="wait",
        workspace=workspace_dir(),
        gate=_Recorder(),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )
    return await runtime.registry.tools[name].prepare(arguments, ctx), ctx


async def _call(runtime: Runtime, run: RunRecord, name: str, arguments: JsonObject) -> tuple[ToolResult, ActionInfo]:
    prepared, ctx = await _prepare(runtime, run, name, arguments)
    return await prepared.run(ctx), prepared.action


async def _chat_run(runtime: Runtime) -> RunRecord:
    """The run of a chat the owner started with choices of their own: YOLO, goal mode, a chosen model and level, the
    research mode; the chat keeps them as its composer shows them."""
    store = runtime.store
    thread: ThreadRecord = await store.create_thread("Plan the week", "ui")
    run: RunRecord = await store.create_run(
        thread.id,
        "Plan the week",
        "research",
        CHOSEN_REF,
        None,
        "ui",
        "high",
        "standard",
        None,
        "yolo",
        True,
        None,
        None,
    )
    choices: ChatChoices = ChatChoices(
        mode="research", model=CHOSEN_REF, effort="high", speed="standard", approvals="yolo", goal_mode=True
    )
    await store.set_chat_choices(thread.id, choices)
    return run


async def test_the_model_can_create_list_and_delete_schedules(runtime: Runtime) -> None:
    run: RunRecord = await _chat_run(runtime)
    created, action = await _call(
        runtime,
        run,
        "schedule_create",
        {"name": "Weekday digest", "goal": "Summarise today's Python news into digest.md", "cron": "0 9 * * 1-5"},
    )
    assert not created.is_error
    assert (action.tool, action.kind, action.risk, action.flags) == (
        "schedule_create",
        "schedule",
        "medium",
        ("persistence",),
    )
    assert "cron 0 9 * * 1-5" in action.summary
    identified: re.Match[str] | None = re.match(r"Scheduled: (sch_\w+) ", created.text)
    assert identified is not None, created.text
    # Told only to ``dotx run``, which can work with no daemon beside it (item 4443).
    assert "dotx daemon" not in created.text
    alone: RunRecord = await _chat_run(runtime)
    await runtime.store._db.execute("UPDATE runs SET source = 'cli' WHERE id = ?", (alone.id,))
    told, _ = await _call(runtime, alone, "schedule_create", {"name": "Digest", "goal": GOAL, "cron": "0 7 * * *"})
    assert "dotx daemon" in told.text
    await _call(runtime, alone, "schedule_delete", {"schedule_id": re.findall(r"sch_\w+", told.text)[0]})
    # The schedule starts its runs as the chat it was made in does, in that chat (item 291).
    kept: ScheduleRecord = await runtime.store.get_schedule(identified.group(1))
    assert (kept.mode, kept.thread_id) == ("research", run.thread_id)
    assert kept.options == ScheduleOptions(
        model=CHOSEN_REF,
        effort="high",
        speed="standard",
        approvals="yolo",
        goal_mode=True,
        timezone=None,
        history_runs=None,
        same_chat=True,
        stop_after_failures=None,
        notify=None,
        agent_id=None,
        # The goal is the run's wording: its firings carry the owner's words the run held, never the goal (item 2611).
        made_by_run=RunMade(owner_words=typed_words(OWNERS_ASK)),
    )

    listed, action = await _call(runtime, run, "schedule_list", {})
    assert (action.kind, action.risk) == ("meta", "safe")
    assert identified.group(1) in listed.text
    assert "Weekday digest" in listed.text
    assert "goal: Summarise today's Python news" in listed.text

    with pytest.raises(ToolInputError, match="either cron or at"):
        await _prepare(
            runtime,
            run,
            "schedule_create",
            {"name": "Both", "goal": "Do something at some point", "cron": "0 9 * * *", "at": "2099-01-01T09:00"},
        )
    with pytest.raises(ToolInputError, match="too often"):
        await _prepare(
            runtime,
            run,
            "schedule_create",
            {"name": "Often", "goal": "Do something every minute", "cron": "* * * * *"},
        )

    deleted, action = await _call(runtime, run, "schedule_delete", {"schedule_id": identified.group(1)})
    assert action.summary == f'Delete schedule "Weekday digest" ({identified.group(1)})'
    assert deleted.text.startswith("Deleted: ")
    with pytest.raises(StoreError, match="not found"):
        await _prepare(runtime, run, "schedule_delete", {"schedule_id": identified.group(1)})
    gone, _ = await _call(runtime, run, "schedule_list", {})
    assert gone.text.startswith("No schedules.")


async def test_the_model_makes_a_schedule_that_watches_mail_and_changes_what_one_watches(runtime: Runtime) -> None:
    """Item 2361: a schedule a run makes can watch its sources (item 2138), so a firing with nothing new runs nothing;
    and a run can set what an existing repeating schedule watches. The owner's mail check ran seven times on
    2026-12-01, five of them to say "nothing new", because the tool could not give it any."""
    run: RunRecord = await _chat_run(runtime)
    created, action = await _call(
        runtime,
        run,
        "schedule_create",
        {"name": "Replies", "goal": "Look for replies to the launch mail", "cron": "0 */2 * * *", "watch": ["mail"]},
    )
    assert not created.is_error, created.text
    assert action.summary.endswith("(runs only when changed: mail)")
    identified: re.Match[str] | None = re.match(r"Scheduled: (sch_\w+) ", created.text)
    assert identified is not None
    schedule_id: str = identified.group(1)
    assert (await runtime.store.get_schedule(schedule_id)).options.watch == ("mail",)
    with pytest.raises(ToolInputError, match="watch goes with a goal and cron"):
        await _prepare(
            runtime,
            run,
            "schedule_create",
            {"name": "Once", "goal": "Look for replies once", "at": "2099-01-01T09:00", "watch": ["mail"]},
        )

    changed, action = await _call(
        runtime, run, "schedule_change", {"schedule_id": schedule_id, "watch": ["github", "mail"]}
    )
    assert not changed.is_error, changed.text
    assert (action.tool, action.risk) == ("schedule_watch", "low")
    assert action.summary == f'Watch github, mail before "Replies" ({schedule_id}) runs'
    kept: ScheduleRecord = await runtime.store.get_schedule(schedule_id)
    assert (kept.options.watch, kept.cron, kept.goal, kept.enabled) == (
        ("github", "mail"),
        "0 */2 * * *",
        "Look for replies to the launch mail",
        True,
    )
    removed, _ = await _call(runtime, run, "schedule_change", {"schedule_id": schedule_id, "watch": []})
    assert not removed.is_error, removed.text
    assert (await runtime.store.get_schedule(schedule_id)).options.watch == ()

    once, _ = await _call(
        runtime, run, "schedule_create", {"name": "Once", "goal": "Look for replies once", "at": "2099-01-01T09:00"}
    )
    single: re.Match[str] | None = re.match(r"Scheduled: (sch_\w+) ", once.text)
    assert single is not None
    with pytest.raises(ToolInputError, match="repeating schedule"):
        await _call(runtime, run, "schedule_change", {"schedule_id": single.group(1), "watch": ["mail"]})


async def test_a_run_moves_pauses_and_resumes_a_schedule_in_place(runtime: Runtime) -> None:
    """Item 4384: "make it eight" and "not this week" change the schedule there is. It was deleted and made again, which
    lost its history; its goal, chat and approvals are not the run's to change."""
    run: RunRecord = await _chat_run(runtime)
    created, _ = await _call(
        runtime, run, "schedule_create", {"name": "Brief", "goal": "Tell me what is new", "cron": "0 9 * * *"}
    )
    match: re.Match[str] | None = re.match(r"Scheduled: (sch_\w+) ", created.text)
    assert match is not None
    schedule_id: str = match.group(1)
    before: ScheduleRecord = await runtime.store.get_schedule(schedule_id)

    moved, action = await _call(runtime, run, "schedule_change", {"schedule_id": schedule_id, "cron": "0 8 * * *"})
    assert not moved.is_error, moved.text
    assert (action.tool, action.risk) == ("schedule_change", "low")
    assert action.summary.startswith(f'Change schedule "Brief" ({schedule_id}): run it at cron 0 8 * * *, first run ')
    now_at: ScheduleRecord = await runtime.store.get_schedule(schedule_id)
    assert (now_at.cron, now_at.enabled) == ("0 8 * * *", True)
    assert (now_at.goal, now_at.options, now_at.created_at) == (before.goal, before.options, before.created_at)

    zone: ZoneInfo = runtime.schedule_zone
    week: datetime = (datetime.now(zone) + timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
    until: str = week.replace(tzinfo=None).isoformat()
    paused, action = await _call(runtime, run, "schedule_change", {"schedule_id": schedule_id, "skip_until": until})
    assert not paused.is_error, paused.text
    assert "no run before" in action.summary
    skipping: ScheduleRecord = await runtime.store.get_schedule(schedule_id)
    assert skipping.enabled and skipping.next_run_at == week.replace(hour=8).timestamp()
    # Setting what it runs first keeps the pause.
    await _call(runtime, run, "schedule_change", {"schedule_id": schedule_id, "watch": ["mail"]})
    assert (await runtime.store.get_schedule(schedule_id)).next_run_at == skipping.next_run_at

    for enabled in (False, True):
        await _call(runtime, run, "schedule_change", {"schedule_id": schedule_id, "enabled": enabled})
        switched: ScheduleRecord = await runtime.store.get_schedule(schedule_id)
        assert switched.enabled is enabled and (switched.next_run_at is not None) is enabled

    with pytest.raises(ToolInputError, match="not in the future"):
        await _prepare(runtime, run, "schedule_change", {"schedule_id": schedule_id, "skip_until": "2020-01-01T00:00"})
    # What it runs first is judged under a name of its own, so nothing else goes with it, an empty time neither.
    beside: JsonObject
    for beside in ({"skip_until": ""}, {"enabled": True}, {"cron": "0 7 * * *"}):
        with pytest.raises(ToolInputError, match="a call of their own"):
            await _prepare(runtime, run, "schedule_change", {"schedule_id": schedule_id, "watch": ["mail"], **beside})


async def _in_chat(runtime: Runtime, run: RunRecord, request: ScheduleRequest) -> ScheduleRecord:
    """The schedule ``request`` as the owner made it for the chat of ``run``."""
    config = runtime.config.scheduler
    return await create_schedule(runtime.store, config, runtime.schedule_zone, request, time.time(), run.thread_id)


def _rewrite(record: ScheduleRecord, goal: str) -> JsonObject:
    return {"schedule_id": record.id, "goal": goal, "revision": schedule_revision(record)}


async def test_a_run_rewrites_what_a_schedule_of_its_chat_does(runtime: Runtime) -> None:
    """Item 4443: a goal that no longer holds is rewritten in place; the schedule was deleted and made again, which lost
    its history, or went on in the old way. Judged as making one is, and its firings get no authority from the run's
    wording: the owner's words alone, those it stood for before and those of the run that changed it."""
    run: RunRecord = await _chat_run(runtime)
    made: ScheduleRecord = await _in_chat(runtime, run, _cron("Invoices", "0 9 28 * *"))
    assert made.options.made_by_run is None, "the owner wrote it"
    goal: str = "Draft the invoices of Koivu and Saaristo.\n" + "Leave the others out. " * 60
    changed, action = await _call(runtime, run, "schedule_change", _rewrite(made, goal))
    assert not changed.is_error, changed.text
    assert (action.tool, action.risk, action.target) == ("schedule_goal", "medium", f"schedule {made.id}")
    assert action.summary == f'Change schedule "Invoices" ({made.id}): from now on: {" ".join(goal.split())}'
    now: ScheduleRecord = await runtime.store.get_schedule(made.id)
    assert (now.goal, now.name, now.cron, now.created_at) == (goal, made.name, made.cron, made.created_at)
    assert now.next_run_at == made.next_run_at and not now.options.from_outside
    assert now.options.made_by_run is not None
    assert now.options.made_by_run.owner_words[:1] == typed_words(GOAL) and not now.options.made_by_run.spoken
    # What a rewrite is written from is read whole, with the revision it names.
    recalled, _ = await _call(runtime, run, "recall", {"id": made.id})
    assert goal in recalled.text and f"(revision {schedule_revision(now)})" in recalled.text
    assert changed.text.endswith(f"revision {schedule_revision(now)}")
    # A move tells no revision: the run may not have read the goal.
    moved, _ = await _call(runtime, run, "schedule_change", {"schedule_id": made.id, "cron": "0 7 28 * *"})
    assert "revision" not in moved.text
    now = await runtime.store.get_schedule(made.id)
    # Moved and rewritten at once, by a run that read a page: marked as one made there, and no later edit clears it.
    page: JsonObject = {"tool": "web_fetch", "ok": True, "seconds": 0.1, "tainted": True}
    await runtime.store.add_event(run.id, "tool_result", page)
    await _call(runtime, run, "schedule_change", {**_rewrite(now, "Draft the invoice of Koivu"), "cron": "0 8 1 * *"})
    outside: ScheduleRecord = await runtime.store.get_schedule(made.id)
    assert (outside.cron, outside.goal, outside.options.from_outside) == (
        "0 8 1 * *",
        "Draft the invoice of Koivu",
        True,
    )
    # A single run keeps its moment.
    once: ScheduleRecord = await _in_chat(runtime, run, _once(runtime, "Call", 90_000.5))
    await _call(runtime, run, "schedule_change", _rewrite(once, "Remind them to call Aino"))
    assert (await runtime.store.get_schedule(once.id)).run_at == once.run_at


async def test_a_goal_is_not_written_over_a_newer_one_nor_where_the_run_could_make_no_schedule(
    runtime: Runtime,
) -> None:
    """The review of item 4443: the owner's edit on the phone was lost to a run that had read the older goal; another
    chat's schedule gave a careful chat that chat's standing yeses; and a bot wrote what Dot's own tools would do."""
    run: RunRecord = await _chat_run(runtime)
    made: ScheduleRecord = await _in_chat(runtime, run, _cron("Invoices", "0 9 28 * *"))
    read: JsonObject = _rewrite(made, "Draft the invoices of Koivu alone")

    async def refused(of: RunRecord, change: JsonObject, words: str) -> None:
        with pytest.raises(ToolInputError, match=words):
            await _prepare(runtime, of, "schedule_change", change)

    # An edit made while the call waits on its card, and one made before the call.
    waiting, ctx = await _prepare(runtime, run, "schedule_change", read)
    edited: ScheduleRequest = _cron("Invoices", "0 9 28 * *").model_copy(update={"goal": "Bill Koivu, Lumi and Aalto"})
    config = runtime.config.scheduler
    await edit_schedule(runtime.store, config, runtime.schedule_zone, made.id, edited, True, time.time())
    with pytest.raises(RunConflict, match="changed meanwhile"):
        await waiting.run(ctx)
    await refused(run, read, "another one by now")
    now: ScheduleRecord = await runtime.store.get_schedule(made.id)
    assert now.goal == "Bill Koivu, Lumi and Aalto"
    change: JsonObject = _rewrite(now, "Draft the invoices of Koivu alone")
    await refused(await _chat_run(runtime), change, "goes on in another chat")
    store: Store = runtime.store
    clerk = await store.create_agent("Clerk", "Clerk", "", None, "yolo", (), None, None)
    mover = await store.create_agent("Mover", "Mover", "", None, "yolo", ("schedule_change",), None, None)
    await refused(run.model_copy(update={"agent_id": clerk.id}), change, "only what runs as itself")
    options: ScheduleOptions = now.options.model_copy(update={"agent_id": mover.id})
    await store.update_schedule(now.id, now.name, now.cron, None, now.goal, now.mode, options, True, now.next_run_at)
    own: JsonObject = _rewrite(await store.get_schedule(now.id), "Draft the invoices of Koivu alone")
    await refused(run.model_copy(update={"agent_id": mover.id}), own, "only if it may make schedules")
    # One made on the phone has no chat before its first run.
    await refused(run, _rewrite(await _schedule(runtime, _cron("New", "0 9 * * *")), "Tell me what is new"), "no chat")
    # A key in a goal is shown to a run as ***, so the run would lose it, whatever else in the goal looks like that.
    keyed: ScheduleRequest = _cron("Shop", "0 9 * * *").model_copy(
        update={"goal": "Ask the shop\n***\nIts password: kuusi-metsa-77"}
    )
    for goal in ("Ask the shop twice\n***\nIts password: ***", "Ask the shop twice"):
        await refused(run, _rewrite(await _in_chat(runtime, run, keyed), goal), "holds a secret")
    ruled: JsonObject = _rewrite(await _in_chat(runtime, run, _cron("Shop", "0 9 * * *")), "Ask the shop\n***\nTwice")
    await _prepare(runtime, run, "schedule_change", ruled)
    # The morning brief writes its goal at every firing: a change of the stored one would say "done" and do nothing.
    brief: ScheduleRecord = await _in_chat(runtime, run, _cron("Morning brief", "0 8 * * *"))
    kept: str | None = await store.kv_get(BRIEF_KEY)
    await store.kv_set(BRIEF_KEY, f'{{"schedule_id": "{brief.id}"}}')
    try:
        await refused(run, _rewrite(brief, "Tell me the weather as well"), "writes its goal itself")
    finally:
        await store.kv_set(BRIEF_KEY, kept or "")


async def test_a_run_has_no_schedule_run_that_asks_the_owner_less(runtime: Runtime) -> None:
    """The security review of item 4384: a run that asks could have a yolo schedule's work done again unasked, and one
    "Always allow" held for every schedule."""
    yolo: RunRecord = await _chat_run(runtime)
    made = [
        await _call(runtime, yolo, "schedule_create", {"name": name, "goal": "Send the invoice", "cron": "0 9 1 * *"})
        for name in ("Invoice", "Other")
    ]
    first, second = (str(re.findall(r"sch_\w+", reply.text)[0]) for reply, _ in made)
    careful: RunRecord = yolo.model_copy(update={"approvals": "ask"})
    paused, _ = await _call(
        runtime, careful, "schedule_change", {"schedule_id": first, "skip_until": "2099-03-01T00:00"}
    )
    assert not paused.is_error, "a longer pause only takes away"
    change: JsonObject
    for change in (
        {"at": "2099-01-01T09:00"},
        {"cron": "*/5 * * * *"},
        {"goal": "Send the invoice to somebody else", "revision": "read"},
        {"goal": "Send the invoice to somebody else", "revision": "read", "enabled": False},
        {"enabled": True},
        {"skip_until": "2099-01-01T00:00"},  # an earlier end of the pause that stands
        {"watch": []},
        {"precheck": None},
    ):
        with pytest.raises(ToolInputError, match="asks the user less"):
            await _prepare(runtime, careful, "schedule_change", {"schedule_id": first, **change})
    # A schedule that names no mode runs in its agent's.
    agent = await runtime.store.create_agent("Clerk", "Clerk", "", None, "yolo", (), None, None)
    kept: ScheduleRecord = await runtime.store.get_schedule(second)
    options: ScheduleOptions = kept.options.model_copy(update={"approvals": None, "agent_id": agent.id})
    await runtime.store.update_schedule(
        kept.id, kept.name, kept.cron, None, kept.goal, kept.mode, options, True, kept.next_run_at
    )
    with pytest.raises(ToolInputError, match="work in yolo"):
        await _prepare(runtime, careful, "schedule_change", {"schedule_id": second, "cron": "*/5 * * * *"})
    off, action = await _call(runtime, careful, "schedule_change", {"schedule_id": first, "enabled": False})
    assert not off.is_error and not (await runtime.store.get_schedule(first)).enabled
    other, _ = await _prepare(runtime, careful, "schedule_change", {"schedule_id": second, "enabled": False})
    assert key_of_action(action) != key_of_action(other.action)


async def test_a_task_started_by_voice_only_takes_away_from_a_schedule(runtime: Runtime) -> None:
    """The review of item 4384: such a task asks before a message or a deletion in every mode, the schedule's runs do
    not. One made by voice asks as the task does, and is moved."""
    spoken: RunRecord = await _chat_run(runtime)
    typed: ScheduleRecord = await _schedule(runtime, _cron("Mails", "0 9 * * *"))
    await runtime.store.add_event(spoken.id, SPOKEN_EVENT, {})
    with pytest.raises(ToolInputError, match="started by voice"):
        await _prepare(runtime, spoken, "schedule_change", {"schedule_id": typed.id, "cron": "0 8 * * *"})
    paused, _ = await _call(
        runtime, spoken, "schedule_change", {"schedule_id": typed.id, "skip_until": "2099-01-01T00:00"}
    )
    assert not paused.is_error, paused.text
    # What it runs first is set as it was before the tool changed.
    watched, _ = await _call(runtime, spoken, "schedule_change", {"schedule_id": typed.id, "watch": ["mail"]})
    assert not watched.is_error, watched.text
    made, _ = await _call(
        runtime, spoken, "schedule_create", {"name": "Said", "goal": "Tell me what is new", "cron": "0 9 * * *"}
    )
    said: str = str(re.findall(r"sch_\w+", made.text)[0])
    moved, _ = await _call(runtime, spoken, "schedule_change", {"schedule_id": said, "cron": "0 8 * * *"})
    assert not moved.is_error and (await runtime.store.get_schedule(said)).cron == "0 8 * * *"


async def test_a_pause_switches_on_only_what_it_says_it_does(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4384, from its review: a schedule that is off is switched on by a pause only when the call and its card say
    so, and a day that passed while the card waited changes nothing."""
    run: RunRecord = await _chat_run(runtime)
    record: ScheduleRecord = await _schedule(runtime, _cron("Brief", "0 9 * * *"))
    await runtime.store.set_schedule_enabled(record.id, False, None)
    pause: JsonObject = {"schedule_id": record.id, "skip_until": "2099-01-01T00:00"}
    with pytest.raises(ToolInputError, match="switched off"):
        await _prepare(runtime, run, "schedule_change", pause)
    asked, ctx = await _prepare(runtime, run, "schedule_change", {**pause, "enabled": True})
    assert "switch it on; no run before" in asked.action.summary
    # The card stood until after the day.
    late: float = datetime(2099, 1, 2, tzinfo=runtime.schedule_zone).timestamp()
    with monkeypatch.context() as patched:
        patched.setattr(schedule_tools.time, "time", lambda: late)
        with pytest.raises(ToolInputError, match="not in the future"):
            await asked.run(ctx)
    assert not (await runtime.store.get_schedule(record.id)).enabled
    assert not (await asked.run(ctx)).is_error
    paused: ScheduleRecord = await runtime.store.get_schedule(record.id)
    assert paused.enabled and paused.next_run_at == datetime(2099, 1, 1, 9, tzinfo=runtime.schedule_zone).timestamp()


async def test_the_model_makes_a_schedule_that_runs_a_check_first(runtime: Runtime) -> None:
    """Item 2657: the tools a run makes and changes schedules with name the check a repeating schedule runs first, so
    that a run needs no call to Dot's own API with its token: on 2026-12-05 one took 18 steps and 1.7M tokens for the
    field the tools could not give."""
    run: RunRecord = await _chat_run(runtime)
    check: Path = checks_dir() / "price-below-90.sh"
    await asyncio.to_thread(check.write_text, "#!/bin/sh\necho '{\"wake\": true}'\n", encoding="utf-8")
    await asyncio.to_thread(check.chmod, 0o700)
    created, action = await _call(
        runtime,
        run,
        "schedule_create",
        {
            "name": "Price",
            "goal": "Tell me when the price is below 90",
            "cron": "0 9 * * *",
            "precheck": "price-below-90.sh",
        },
    )
    assert not created.is_error, created.text
    assert action.summary.endswith("(runs only if its check says so: price-below-90.sh)")
    identified: re.Match[str] | None = re.match(r"Scheduled: (sch_\w+) ", created.text)
    assert identified is not None
    schedule_id: str = identified.group(1)
    assert (await runtime.store.get_schedule(schedule_id)).options.precheck == "price-below-90.sh"

    # A watch call sets, keeps and clears the check as the API's PATCH does, and leaves the rest of the schedule be.
    changed, action = await _call(
        runtime, run, "schedule_change", {"schedule_id": schedule_id, "precheck": "price-below-90.sh"}
    )
    assert not changed.is_error, changed.text
    assert action.summary == f'Run "Price" ({schedule_id}) only if its check price-below-90.sh says to wake'
    kept: ScheduleRecord = await runtime.store.get_schedule(schedule_id)
    assert (kept.options.precheck, kept.cron, kept.goal, kept.enabled) == (
        "price-below-90.sh",
        "0 9 * * *",
        "Tell me when the price is below 90",
        True,
    )
    cleared, action = await _call(runtime, run, "schedule_change", {"schedule_id": schedule_id, "precheck": None})
    assert not cleared.is_error, cleared.text
    assert action.summary == f'Run "Price" ({schedule_id}) every firing'
    assert (await runtime.store.get_schedule(schedule_id)).options.precheck is None

    # A check and watched sources are not two ways to start one schedule: the card refuses before it asks.
    with pytest.raises(ToolInputError, match="not both"):
        await _prepare(
            runtime,
            run,
            "schedule_create",
            {
                "name": "Both",
                "goal": "Tell me when the price is below 90",
                "cron": "0 9 * * *",
                "watch": ["mail"],
                "precheck": "price-below-90.sh",
            },
        )
    await _call(runtime, run, "schedule_change", {"schedule_id": schedule_id, "precheck": "price-below-90.sh"})
    with pytest.raises(ToolInputError, match="not both"):
        await _prepare(runtime, run, "schedule_change", {"schedule_id": schedule_id, "watch": ["mail"]})

    # The name is the file's, held to the checks folder as the API holds it.
    with pytest.raises(ToolInputError, match="file name"):
        await _prepare(
            runtime,
            run,
            "schedule_create",
            {"name": "Nested", "goal": "Tell me when the price is below 90", "cron": "0 9 * * *", "precheck": "a/b.sh"},
        )
    with pytest.raises(PrecheckError, match="not a file"):
        await _call(
            runtime,
            run,
            "schedule_create",
            {
                "name": "Absent",
                "goal": "Tell me when the price is below 90",
                "cron": "0 9 * * *",
                "precheck": "absent.sh",
            },
        )
    with pytest.raises(ToolInputError, match="repeating schedule"):
        await _prepare(
            runtime,
            run,
            "schedule_create",
            {
                "name": "Once",
                "goal": "Tell me when the price is below 90 once",
                "at": "2099-01-01T09:00",
                "precheck": "price-below-90.sh",
            },
        )


async def test_only_listing_schedules_is_open_to_research_runs(runtime: Runtime) -> None:
    research: set[str] = {tool.spec.name for tool in tools_for_mode(runtime.registry, "research")}
    assert "schedule_list" in research
    assert {"schedule_create", "schedule_delete"}.isdisjoint(research)
    task: set[str] = {tool.spec.name for tool in tools_for_mode(runtime.registry, "task")}
    assert {"schedule_create", "schedule_list", "schedule_delete"} <= task


async def test_the_number_of_switched_on_schedules_is_limited(runtime: Runtime) -> None:
    limit: int = runtime.config.scheduler.max_schedules
    for number in range(limit):
        await _schedule(runtime, _cron(f"Schedule {number}", "0 9 * * *"))
    with pytest.raises(ToolExecutionError, match="too many schedules"):
        await _schedule(runtime, _cron("One too many", "0 9 * * *"))


async def test_a_schedule_added_switched_off_takes_no_room_until_it_is_switched_on(runtime: Runtime) -> None:
    """Item 464: a template's schedule is added switched off, so it waits for no firing and takes none of the room for
    the ones switched on; its time is checked as any schedule's, and switching it on checks the room."""
    limit: int = runtime.config.scheduler.max_schedules
    for number in range(limit):
        await _schedule(runtime, _cron(f"Schedule {number}", "0 9 * * *"))
    scheduler = runtime.config.scheduler
    off: ScheduleRecord = await create_schedule_off(
        runtime.store, scheduler, runtime.schedule_zone, _cron("Read me first", "0 9 * * 1-5"), time.time()
    )
    assert (off.enabled, off.next_run_at) == (False, None)
    assert (await runtime.store.get_schedule(off.id)).enabled is False
    with pytest.raises(ToolExecutionError, match="too many schedules"):
        await enable_schedule(runtime.store, scheduler, runtime.schedule_zone, off.id, time.time())
    with pytest.raises(ToolInputError):
        await create_schedule_off(runtime.store, scheduler, runtime.schedule_zone, _cron("Too often", "* * * * *"), 0.0)


# --------------------------------------------------------------------------------- firing and skipping


def _missed(feed: Subscription) -> list[tuple[str, str, str]]:
    """The firings ``feed`` (of ``schedule_missed``) was told were missed so far: the run id, name and status."""
    events: list[EventRecord] = [feed.queue.get_nowait() for _ in range(feed.queue.qsize())]
    return [(event.run_id, str(event.data["name"]), str(event.data["status"])) for event in events]


async def test_an_overdue_firing_is_skipped_and_the_next_one_planned(runtime: Runtime, scheduler: Scheduler) -> None:
    # Past the window in which a missed firing runs late (item 1204).
    window_s: int = runtime.config.scheduler.catch_up_s
    threads_before: int = len(await runtime.store.list_threads(1000))

    recurring: ScheduleRecord = await _schedule(runtime, _cron("Daily", "0 9 * * *"))
    late: float = _planned(recurring) + window_s + 120
    async with runtime.bus.subscribe_kinds(frozenset({SCHEDULE_MISSED_EVENT})) as feed:
        await scheduler.tick(late)
        told: list[tuple[str, str, str]] = _missed(feed)
    skipped: ScheduleRecord = await runtime.store.get_schedule(recurring.id)
    # Item 151: nobody saw the firing go, so the owner is told.
    assert told == [(SYSTEM_RUN_ID, "Daily", skipped.last_status)]
    assert skipped.last_status.startswith("skipped: ") and "overdue" in skipped.last_status
    assert skipped.skipped_in_row == 1
    assert skipped.enabled
    assert skipped.next_run_at == next_firing("0 9 * * *", late, runtime.schedule_zone)
    assert (skipped.last_run_at, skipped.thread_id) == (None, None)
    assert len(await runtime.store.list_threads(1000)) == threads_before


def _without_a_model(runtime: Runtime) -> Runtime:
    """The runtime as it is, its main model a reference that cannot start a run."""
    models: ModelsConfig = runtime.config.models.model_copy(update={"main": "nonsense"})
    return dataclasses.replace(
        runtime, config=runtime.config.model_copy(update={"models": models}), main_model=MainModel(models)
    )


async def test_a_firing_that_cannot_start_leaves_no_thread_behind(runtime: Runtime) -> None:
    broken: Runtime = _without_a_model(runtime)
    manager: RunManager = RunManager(broken)
    threads_before: int = len(await runtime.store.list_threads(1000))

    recurring: ScheduleRecord = await _schedule(runtime, _cron("Broken", "0 9 * * *"))
    now: float = _planned(recurring) + 5
    async with runtime.bus.subscribe_kinds(frozenset({SCHEDULE_MISSED_EVENT})) as feed:
        await Scheduler(broken, manager).tick(now)
        told: list[tuple[str, str, str]] = _missed(feed)
        failed: ScheduleRecord = await runtime.store.get_schedule(recurring.id)
        assert failed.next_run_at is not None
        # The next firing fails the same way: the owner was told already.
        await Scheduler(broken, manager).tick(failed.next_run_at + 5)
        told_again: list[tuple[str, str, str]] = _missed(feed)

    assert failed.last_status.startswith("failed to start: a model reference must look like")
    assert failed.next_run_at == next_firing("0 9 * * *", now, runtime.schedule_zone)
    assert told == [(SYSTEM_RUN_ID, "Broken", failed.last_status)] and told_again == []
    assert (await runtime.store.get_schedule(recurring.id)).last_status == failed.last_status
    assert len(await runtime.store.list_threads(1000)) == threads_before


class _QueueFails(EventBus):
    """A bus whose store fails as a run is queued: the run's record is made, and its start fails after."""

    async def emit(self, run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
        if kind == "run_queued":
            raise StoreError("the database is locked", {"run_id": run_id})
        return await super().emit(run_id, kind, data, persist)


async def test_a_firing_whose_run_fails_after_it_was_made_leaves_no_run_behind(runtime: Runtime) -> None:
    failing: Runtime = dataclasses.replace(runtime, bus=_QueueFails(runtime.store))
    runs_before: int = len(await runtime.store.list_runs(1000, None))

    recurring: ScheduleRecord = await _schedule(runtime, _cron("Queue fails", "0 9 * * *"))
    await Scheduler(failing, RunManager(failing)).tick(_planned(recurring) + 5)

    failed: ScheduleRecord = await runtime.store.get_schedule(recurring.id)
    assert failed.last_status == "failed to start: the database is locked"
    assert len(await runtime.store.list_runs(1000, None)) == runs_before


class _OwnerSwitchesTheOtherOff(RunManager):
    """While the tick fires the first of two schedules, the owner switches the other off; no run starts here."""

    def __init__(self, runtime: Runtime, schedule_of: dict[str, str]) -> None:
        super().__init__(runtime)
        self._schedule_of: dict[str, str] = schedule_of
        self.started: list[str] = []

    async def start_firing(
        self,
        goal: str,
        opening: str,
        mode: RunMode,
        model: str | None,
        thread_id: str,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        carried: tuple[str, ...],
        owner_words: tuple[OwnerWord, ...],
        skills: tuple[str, ...] = (),
        from_outside: bool = False,
        *,
        spoken: bool,
        wait_noted: bool,
    ) -> RunRecord:
        self.started.append(goal)
        for other, schedule_id in self._schedule_of.items():
            if other != goal:
                await self._runtime.store.set_schedule_enabled(schedule_id, False, None)
        raise ConfigError("no run starts in this test", {"goal": goal})


async def test_a_schedule_switched_off_while_the_tick_fires_another_does_not_fire(runtime: Runtime) -> None:
    """Item 136: each schedule is read again just before it fires, so the tick does not act on what it listed."""
    goals: tuple[str, str] = ("Say ping.", "Say pong.")
    schedules: list[ScheduleRecord] = [
        await _schedule(
            runtime,
            ScheduleRequest(name=goal, goal=goal, cron="0 9 * * *", at=None, mode="research", options=UNSET_OPTIONS),
        )
        for goal in goals
    ]
    manager: _OwnerSwitchesTheOtherOff = _OwnerSwitchesTheOtherOff(
        runtime, {record.goal: record.id for record in schedules}
    )
    await Scheduler(runtime, manager).tick(max(_planned(record) for record in schedules) + 5)
    assert len(manager.started) == 1


async def test_upcoming_routines_and_watchers_keep_the_mac_awake(runtime: Runtime) -> None:
    manager: RunManager = RunManager(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    assert not await _dot_needs_awake(manager, runtime, scheduler)

    far: ScheduleRecord = await _schedule(runtime, _once(runtime, "Later routine", 600))
    early: ScheduleRecord = await create_schedule_off(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        _once(runtime, "Disabled routine", 90),
        time.time(),
    )
    assert not await _dot_needs_awake(manager, runtime, scheduler)
    assert far.enabled and not early.enabled
    near: ScheduleRecord = await _schedule(runtime, _once(runtime, "Soon routine", 90))
    assert await _dot_needs_awake(manager, runtime, scheduler)
    await runtime.store.delete_schedule(near.id)

    now: float = time.time()
    watcher: WatcherRecord = await add_watcher(
        runtime.store, WatcherRequest(name="Upcoming check", kind="github", minutes=5), now
    )
    try:
        await update_state(
            runtime.store, watcher.id, lambda state: state.model_copy(update={"next_look_at": now + 600})
        )
        assert not await _dot_needs_awake(manager, runtime, scheduler)
        await update_state(runtime.store, watcher.id, lambda state: state.model_copy(update={"next_look_at": now + 90}))
        assert await _dot_needs_awake(manager, runtime, scheduler)

        stop: Path = failsafe_path()
        await asyncio.to_thread(stop.touch)
        try:
            assert not await _dot_needs_awake(manager, runtime, scheduler)
        finally:
            await asyncio.to_thread(stop.unlink)
    finally:
        await remove_watcher(runtime.store, watcher.id)


async def test_while_the_emergency_stop_is_engaged_a_due_schedule_is_skipped_to_its_next_time(
    runtime: Runtime,
) -> None:
    """Item 136: no schedule fires while the owner's emergency stop is engaged; the firing is skipped, saying why. The
    runtime's model cannot start a run, so a firing would show as a failed start."""
    broken: Runtime = _without_a_model(runtime)
    threads_before: int = len(await runtime.store.list_threads(1000))
    recurring: ScheduleRecord = await _schedule(runtime, _cron("Held", "0 9 * * *"))
    now: float = _planned(recurring) + 5
    stop: Path = failsafe_path()
    await asyncio.to_thread(stop.touch)
    try:
        await Scheduler(broken, RunManager(broken)).tick(now)
    finally:
        await asyncio.to_thread(stop.unlink)
    held: ScheduleRecord = await runtime.store.get_schedule(recurring.id)
    assert held.last_status == "skipped: the emergency stop is engaged"
    assert held.skipped_in_row == 1
    assert held.next_run_at == next_firing("0 9 * * *", now, runtime.schedule_zone)
    assert (held.last_run_at, held.thread_id) == (None, None)
    assert len(await runtime.store.list_threads(1000)) == threads_before


class _StartsAndEnds(RunManager):
    """Starts every firing's run as a record of the store, which ends done once the test lets it (``ends``); no model
    runs."""

    def __init__(self, runtime: Runtime) -> None:
        super().__init__(runtime)
        self.goals: list[str] = []
        self.from_outside: list[bool] = []
        self.ends: asyncio.Event = asyncio.Event()

    async def start_firing(
        self,
        goal: str,
        opening: str,
        mode: RunMode,
        model: str | None,
        thread_id: str,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        carried: tuple[str, ...],
        owner_words: tuple[OwnerWord, ...],
        skills: tuple[str, ...] = (),
        from_outside: bool = False,
        *,
        spoken: bool,
        wait_noted: bool,
    ) -> RunRecord:
        self.goals.append(goal)
        self.from_outside.append(from_outside)
        return await self._runtime.store.create_run(
            thread_id,
            goal,
            mode,
            f"ollama:{MODEL}",
            None,
            SCHEDULE_SOURCE,
            "medium",
            speed,
            None,
            "ask",
            False,
            None,
            None,
        )

    async def wait(self, run_id: str) -> RunRecord:
        await self.ends.wait()
        await self._runtime.store.finish_run(run_id, "done", "pong")
        return await self._runtime.store.get_run(run_id)


class _Starts(_StartsAndEnds):
    """Keeps the opening of every run a firing starts, and starts it as :class:`_StartsAndEnds` does, ended at once."""

    def __init__(self, runtime: Runtime) -> None:
        super().__init__(runtime)
        self.started: list[str] = []
        self.ends.set()

    async def start_firing(
        self,
        goal: str,
        opening: str,
        mode: RunMode,
        model: str | None,
        thread_id: str,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        carried: tuple[str, ...],
        owner_words: tuple[OwnerWord, ...],
        skills: tuple[str, ...] = (),
        from_outside: bool = False,
        *,
        spoken: bool,
        wait_noted: bool,
    ) -> RunRecord:
        self.started.append(opening)
        return await super().start_firing(
            goal,
            opening,
            mode,
            model,
            thread_id,
            effort,
            speed,
            approvals,
            goal_mode,
            carried,
            owner_words,
            spoken=spoken,
            wait_noted=wait_noted,
        )


async def test_a_schedule_whose_running_status_was_not_written_is_free_once_its_run_ends(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The code review's O3: the schedule was marked as running a run before its status was written, and freed only by
    a watch started after that write; a write the store failed kept it running for good, so every later firing was
    skipped as if its run were still going."""
    write_status = runtime.store.set_schedule_status

    async def fails_on_running(schedule_id: str, status: str) -> None:
        if status == "running":
            raise StoreError("the database is locked", {"schedule_id": schedule_id})
        await write_status(schedule_id, status)

    monkeypatch.setattr(runtime.store, "set_schedule_status", fails_on_running)
    recurring: ScheduleRecord = await _schedule(runtime, _cron("Often", "*/5 * * * *"))
    manager: _StartsAndEnds = _StartsAndEnds(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    try:
        await scheduler.tick(_planned(recurring) + 5)
        manager.ends.set()
        fired: ScheduleRecord = await _until_over(runtime, recurring.id)
        await scheduler.tick(_planned(fired) + 5)
    finally:
        await scheduler.drain()
    assert manager.goals == [GOAL, GOAL]
    assert (await runtime.store.get_schedule(recurring.id)).last_status != "skipped: the previous task was still going"


class _FailsThenStarts(_StartsAndEnds):
    """Starts a firing's run as :class:`_StartsAndEnds` does once two starts failed: one with Dot's own error, one with
    a crash."""

    def __init__(self, runtime: Runtime) -> None:
        super().__init__(runtime)
        self.failures: list[Exception] = [ConfigError("the model is gone", {}), RuntimeError("the start crashed")]

    async def start_firing(
        self,
        goal: str,
        opening: str,
        mode: RunMode,
        model: str | None,
        thread_id: str,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        carried: tuple[str, ...],
        owner_words: tuple[OwnerWord, ...],
        skills: tuple[str, ...] = (),
        from_outside: bool = False,
        *,
        spoken: bool,
        wait_noted: bool,
    ) -> RunRecord:
        if self.failures:
            raise self.failures.pop(0)
        return await super().start_firing(
            goal,
            opening,
            mode,
            model,
            thread_id,
            effort,
            speed,
            approvals,
            goal_mode,
            carried,
            owner_words,
            spoken=spoken,
            wait_noted=wait_noted,
        )


async def test_a_one_time_schedule_whose_run_does_not_start_stays_due_and_fires_later(runtime: Runtime) -> None:
    """Item 351: a one-time schedule's firing switched it off before its run started, so one whose start failed (Dot's
    error, or a crash) never fired. It stays due now, and fires once its run can start; it is tried again a minute after
    the first failure and twice as long after each next one, not at every tick."""
    once: ScheduleRecord = await _schedule(runtime, _once(runtime, "Flaky once", 60.0))
    manager: _FailsThenStarts = _FailsThenStarts(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    due: float = _planned(once)
    try:
        await scheduler.tick(due + 5)
        refused: ScheduleRecord = await runtime.store.get_schedule(once.id)
        assert (refused.enabled, refused.next_run_at) == (True, due), refused
        assert refused.last_status == "failed to start: the model is gone"
        # Within the minute after the failure, a tick leaves it due and does not try it.
        await scheduler.tick(due + 30)
        assert len(manager.failures) == 1
        await scheduler.tick(due + 70)
        crashed: ScheduleRecord = await runtime.store.get_schedule(once.id)
        assert (crashed.enabled, crashed.next_run_at, crashed.last_status) == (
            True,
            due,
            "failed to fire: RuntimeError",
        )
        # The second failure in a row waits two minutes, unless the owner gives the schedule a new time meanwhile.
        await scheduler.tick(due + 180)
        assert (await runtime.store.get_schedule(once.id)).last_status == "failed to fire: RuntimeError"
        await runtime.store.set_schedule_enabled(once.id, True, due + 150)
        await scheduler.tick(due + 182)
        manager.ends.set()
        fired: ScheduleRecord = await _until_over(runtime, once.id)
    finally:
        await scheduler.drain()
    assert (fired.enabled, fired.next_run_at, fired.last_status, manager.goals) == (False, None, "done", [GOAL])


async def test_switching_off_a_claimed_one_time_schedule_keeps_it_off(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    once: ScheduleRecord = await _schedule(runtime, _once(runtime, "Turned off", 60.0))
    due: float = _planned(once)
    scheduler: Scheduler = Scheduler(runtime, RunManager(runtime))

    async def disable_during_start(
        record: ScheduleRecord, _opening: str, _thread_id: str, _carried: tuple[str, ...], _wait_noted: bool
    ) -> RunRecord:
        assert (await runtime.store.get_schedule(record.id)).last_status == "starting"
        await disable_schedule(runtime.store, record.id)
        raise ToolExecutionError("the model is gone", {})

    monkeypatch.setattr(scheduler, "_start", disable_during_start)
    async with runtime.bus.subscribe_kinds(frozenset({SCHEDULE_MISSED_EVENT})) as feed:
        try:
            await scheduler.tick(due)
        finally:
            await scheduler.drain()
        told: list[tuple[str, str, str]] = _missed(feed)
    off: ScheduleRecord = await runtime.store.get_schedule(once.id)
    assert (off.enabled, off.next_run_at) == (False, None)
    assert told == [(SYSTEM_RUN_ID, once.name, "failed to start: the model is gone")]


async def test_a_firing_that_fails_is_counted_leaves_no_chat_and_the_schedule_fires_again(runtime: Runtime) -> None:
    """The code review's O3-O6: a firing whose run does not start, with Dot's error or with a crash, leaves no chat
    behind either way and counts in a row with its error, which ``dotx stats`` shows; the next firing starts its run
    and clears the count."""
    threads_before: int = len(await runtime.store.list_threads(1000))
    recurring: ScheduleRecord = await _schedule(runtime, _cron("Flaky", "*/5 * * * *"))
    manager: _FailsThenStarts = _FailsThenStarts(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    try:
        await scheduler.tick(_planned(recurring) + 5)
        once: ScheduleRecord = await runtime.store.get_schedule(recurring.id)
        await scheduler.tick(_planned(once) + 5)
        twice: ScheduleRecord = await runtime.store.get_schedule(recurring.id)
        counted: FiringFailures = parse_failures(await runtime.store.kv_get(SCHEDULE_FAILURES_KEY))
        threads_after_failures: int = len(await runtime.store.list_threads(1000))
        await scheduler.tick(_planned(twice) + 5)
        manager.ends.set()
        fired: ScheduleRecord = await _until_over(runtime, recurring.id)
    finally:
        await scheduler.drain()
    assert once.last_status == "failed to start: the model is gone"
    assert twice.last_status == "failed to fire: RuntimeError"
    failing = counted.schedules[recurring.id]
    assert (failing.failures_in_row, failing.last_error) == (2, "failed to fire: RuntimeError")
    assert threads_after_failures == threads_before
    assert (fired.last_status, manager.goals) == ("done", [GOAL])
    assert recurring.id not in parse_failures(await runtime.store.kv_get(SCHEDULE_FAILURES_KEY)).schedules


async def test_a_schedule_left_starting_or_running_is_marked_interrupted_and_logged_as_the_scheduler_starts(
    runtime: Runtime,
) -> None:
    """The code review's O3-O6: a schedule whose run was watched by the process before this one is not left running."""
    running: ScheduleRecord = await _schedule(runtime, _cron("Left running", "0 9 * * *"))
    starting: ScheduleRecord = await _schedule(runtime, _cron("Left starting", "0 10 * * *"))
    ended: ScheduleRecord = await _schedule(runtime, _cron("Ended", "0 11 * * *"))
    await runtime.store.set_schedule_status(running.id, "running")
    await runtime.store.set_schedule_status(starting.id, "starting")
    await runtime.store.set_schedule_status(ended.id, "done")
    scheduler: Scheduler = Scheduler(runtime, RunManager(runtime))
    with capture_logs() as logs:
        await scheduler.start()
        await scheduler.stop()
    statuses: list[str] = [
        (await runtime.store.get_schedule(record.id)).last_status for record in (running, starting, ended)
    ]
    assert statuses == ["interrupted", "interrupted", "done"]
    # The run that was under way counts as a failure in its schedule's row (item 1105); one not yet started does not.
    rows: list[int] = [
        (await runtime.store.get_schedule(record.id)).runs_failed_in_row for record in (running, starting)
    ]
    assert rows == [1, 0], rows
    told: list[tuple[object, object]] = [
        (entry["schedule_id"], entry["status"]) for entry in logs if entry["event"] == "schedule_interrupted"
    ]
    assert sorted(map(str, told)) == sorted(map(str, [(running.id, "running"), (starting.id, "starting")]))


async def _fired_then_the_process_is_gone(
    runtime: Runtime, name: str, failed_before: int
) -> tuple[ScheduleRecord, str]:
    """A recurring schedule with ``failed_before`` failed runs in a row, fired by a scheduler whose watcher then goes
    with its process before the run ends (the run never ends while the watcher waits); the schedule says ``running``
    and the id of the run that its firing started."""
    recurring: ScheduleRecord = await _schedule(runtime, _cron(name, "*/5 * * * *"))
    for _ in range(failed_before):
        await runtime.store.record_schedule_outcome(recurring.id, "failed", None)
    manager: _StartsAndEnds = _StartsAndEnds(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    await scheduler.tick(_planned(recurring) + 5)
    watchers: list[asyncio.Task[None]] = list(scheduler._watchers)
    for watcher in watchers:
        watcher.cancel()
    await asyncio.wait(watchers)
    fired: ScheduleRecord = await runtime.store.get_schedule(recurring.id)
    assert fired.last_status == "running"
    runs: list[RunRecord] = await _runs_in(runtime, fired)
    assert len(runs) == 1
    return fired, runs[0].id


async def test_a_restart_settles_a_firing_whose_run_ended_done_instead_of_interrupting_it(runtime: Runtime) -> None:
    """Item 3074: a schedule whose last run is durably done but whose watcher went with the process before it wrote the
    end is settled from that run, as the watcher would have: done, its row of failures cleared. Before, the restart
    recorded an interruption first, and a schedule with one failure in a row was switched off for a run that worked."""
    fired, run_id = await _fired_then_the_process_is_gone(runtime, "Worked", failed_before=1)
    await runtime.store.finish_run(run_id, "done", "pong")
    scheduler: Scheduler = Scheduler(runtime, RunManager(runtime))
    await scheduler.start()
    await scheduler.stop()
    after: ScheduleRecord = await runtime.store.get_schedule(fired.id)
    assert (after.enabled, after.last_status, after.runs_failed_in_row) == (True, "done", 0), after
    assert after.next_run_at == fired.next_run_at


async def test_a_restart_counts_a_failed_firing_once_and_a_cut_one_as_interrupted(runtime: Runtime) -> None:
    """Item 3074: a run that failed on its own is counted as failed, once, however many times the scheduler starts; one
    the daemon's end cut (closed as ``daemon_restarted`` before the scheduler starts) is the interruption it was."""
    failed, failed_run = await _fired_then_the_process_is_gone(runtime, "Failed", failed_before=0)
    cut, _ = await _fired_then_the_process_is_gone(runtime, "Cut", failed_before=0)
    await runtime.store.finish_run(failed_run, "failed", "the tool broke")
    await runtime.store.mark_interrupted_runs(["gone"])
    for _ in range(2):
        scheduler: Scheduler = Scheduler(runtime, RunManager(runtime))
        await scheduler.start()
        await scheduler.stop()
    failed_after: ScheduleRecord = await runtime.store.get_schedule(failed.id)
    cut_after: ScheduleRecord = await runtime.store.get_schedule(cut.id)
    assert (failed_after.last_status, failed_after.runs_failed_in_row) == ("failed", 1), failed_after
    # An interruption counts once, and the task is queued to be tried again (item 1206), as it was.
    assert cut_after.last_status.startswith("retrying at"), cut_after
    assert cut_after.runs_failed_in_row == 1, cut_after


@pytest.mark.parametrize("error", [StoreError("the store is locked", {}), RuntimeError("boom")])
async def test_a_firing_that_fails_to_fire_is_told_once_and_never_at_the_level_never(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """Item 3720: a firing that fails before its run starts, with Dot's error or with a crash, is told as a missed
    firing at "problems" and "always", once while it fails the same way, and not at "never"."""
    records: dict[str, ScheduleRecord] = {}
    for level in ("problems", "always", "never"):
        request: ScheduleRequest = _cron(f"Breaks, {level}, {type(error).__name__}", "0 9 * * *")
        options: ScheduleOptions = UNSET_OPTIONS.model_copy(update={"notify": level})
        records[level] = await _schedule(runtime, request.model_copy(update={"options": options}))
    broken: frozenset[str] = frozenset(record.id for record in records.values())
    scheduler: Scheduler = Scheduler(runtime, _Starts(runtime))
    history: Callable[[ScheduleRecord, ZoneInfo], Awaitable[tuple[bool, Digest]]] = scheduler._history

    async def breaks(record: ScheduleRecord, zone: ZoneInfo) -> tuple[bool, Digest]:
        if record.id in broken:
            raise error
        return await history(record, zone)

    monkeypatch.setattr(scheduler, "_history", breaks)
    first: float = max(_planned(record) for record in records.values()) + 5
    async with runtime.bus.subscribe_kinds(frozenset({SCHEDULE_MISSED_EVENT})) as feed:
        # Kept, not printed: a traceback drawn with its locals at each failure takes seconds.
        with capture_logs():
            try:
                await scheduler.tick(first)
                # Past the wait after a first failure, so that each is tried again and fails the same way.
                await scheduler.tick(first + 120)
            finally:
                await scheduler.drain()
        told: list[tuple[str, str, str]] = [
            entry for entry in _missed(feed) if entry[1] in {record.name for record in records.values()}
        ]
    status: str = f"failed to fire: {'the store is locked' if isinstance(error, StoreError) else 'RuntimeError'}"
    assert sorted(told) == sorted((SYSTEM_RUN_ID, records[level].name, status) for level in ("problems", "always"))
    for record in records.values():
        failed: FiringFailure | None = await firing_failure(runtime.store, record.id)
        assert failed is not None and failed.failures_in_row == 2
        assert (await runtime.store.get_schedule(record.id)).last_status == status


async def _ends_told_by_two_restarts(runtime: Runtime, schedule_id: str) -> list[tuple[object, object]]:
    """The ends ``(run, status)`` of ``schedule_id`` told while the scheduler starts twice."""
    async with runtime.bus.subscribe_kinds(frozenset({SCHEDULE_RUN_ENDED_EVENT})) as feed:
        for _ in range(2):
            scheduler: Scheduler = Scheduler(runtime, RunManager(runtime))
            await scheduler.start()
            await scheduler.stop()
        events: list[EventRecord] = [feed.queue.get_nowait() for _ in range(feed.queue.qsize())]
    return [
        (event.data["run_id"], event.data["status"]) for event in events if event.data["schedule_id"] == schedule_id
    ]


async def test_a_failed_end_settled_as_the_scheduler_starts_is_told_once(runtime: Runtime) -> None:
    """Item 3720: a run that failed while the daemon was down is told as its watch would have told it, once, over two
    starts."""
    failed, run_id = await _fired_then_the_process_is_gone(runtime, "Failed while down", failed_before=0)
    await runtime.store.finish_run(run_id, "failed", "the tool broke")
    assert await _ends_told_by_two_restarts(runtime, failed.id) == [(run_id, "failed")]


async def test_a_run_by_hand_settled_as_the_scheduler_starts_is_told_whatever_the_level(runtime: Runtime) -> None:
    """Item 3720: a run the owner started by hand is told at its end at any level, also when the daemon's start settles
    it."""
    request: ScheduleRequest = _cron("Quiet, by hand", "0 9 * * *")
    options: ScheduleOptions = UNSET_OPTIONS.model_copy(update={"notify": "never"})
    quiet: ScheduleRecord = await _schedule(runtime, request.model_copy(update={"options": options}))
    scheduler: Scheduler = Scheduler(runtime, _StartsAndEnds(runtime))
    run: RunRecord = await scheduler.fire_by_hand(quiet.id, time.time())
    watchers: list[asyncio.Task[None]] = list(scheduler._watchers)
    for watcher in watchers:
        watcher.cancel()
    await asyncio.wait(watchers)
    await runtime.store.finish_run(run.id, "done", "pong")
    assert await _ends_told_by_two_restarts(runtime, quiet.id) == [(run.id, "done")]


async def test_a_one_time_firing_a_crash_cut_before_its_run_is_due_again_unless_its_run_was_made(
    runtime: Runtime,
) -> None:
    """Item 386: a one-time firing switched its schedule off as it was recorded, so a process that died before the run
    was under way left it off for good. As the scheduler starts it is due again at the time it fired; one whose run had
    been made all the same stays off, so that it does not run twice."""
    cut: ScheduleRecord = await _schedule(runtime, _once(runtime, "Cut once", 60.0))
    made: ScheduleRecord = await _schedule(runtime, _once(runtime, "Made once", 60.0))
    fired: float = time.time()
    for record in (cut, made):
        thread: ThreadRecord = await runtime.store.create_thread(record.name, SCHEDULE_SOURCE)
        await runtime.store.link_schedule_thread(thread.id, record.id)
        await runtime.store.record_schedule_fire(record.id, fired, None, thread.id, "starting")
        if record is made:
            await runtime.store.create_run(
                thread.id,
                GOAL,
                "research",
                f"ollama:{MODEL}",
                None,
                SCHEDULE_SOURCE,
                "medium",
                "standard",
                None,
                "ask",
                False,
                None,
                None,
            )
    scheduler: Scheduler = Scheduler(runtime, RunManager(runtime))
    await scheduler.start()
    await scheduler.stop()
    again: ScheduleRecord = await runtime.store.get_schedule(cut.id)
    kept: ScheduleRecord = await runtime.store.get_schedule(made.id)
    assert (again.enabled, again.next_run_at, again.last_status) == (True, fired, "interrupted")
    assert (kept.enabled, kept.next_run_at, kept.last_status) == (False, None, "interrupted")


async def test_dotx_stats_counts_what_waits_and_will_not_move_on_by_itself(
    runtime: Runtime, capsys: pytest.CaptureFixture[str]
) -> None:
    """The code review's O3-O6: a schedule marked running with no run at work, a chat whose queued message nothing moves
    on and one held for the owner are counted; a schedule whose firings fail is named with how many in a row and its
    error."""
    before: StuckWork = await asyncio.to_thread(collect_stuck, db_path())
    stale: ScheduleRecord = await _schedule(runtime, _cron("Left running", "0 9 * * *"))
    await runtime.store.set_schedule_status(stale.id, "running")
    failing: ScheduleRecord = await _schedule(runtime, _cron("Flaky", "0 10 * * *"))
    await record_firing_failure(runtime.store, failing.id, time.time(), "failed to start: the model is gone")
    stalled: ThreadRecord = await runtime.store.create_thread("Stalled", "test")
    held: ThreadRecord = await runtime.store.create_thread("Held", "test")
    for thread in (stalled, held):
        await runtime.store.add_queued(
            thread.id,
            "Then say pong.",
            (),
            "research",
            None,
            None,
            "standard",
            None,
            NO_PICKS,
            None,
            None,
            None,
            "test",
        )
    await runtime.store.hold_queue(held.id)
    try:
        after: StuckWork = await asyncio.to_thread(collect_stuck, db_path())
        assert await cmd_stats(StatsCommand(name="stats", days=1, by="model", run=None)) == 0
        printed: str = capsys.readouterr().out
    finally:
        await runtime.store.delete_threads([stalled.id, held.id])
    added: tuple[int, int, int] = (
        after.stale_schedules - before.stale_schedules,
        after.stalled_queues - before.stalled_queues,
        after.held_queues - before.held_queues,
    )
    assert added == (1, 1, 1)
    assert "failing schedules: 1" in printed
    assert "    Flaky: 1 firings failed in a row, the last " in printed
    assert "the model is gone" in printed


async def test_a_one_time_schedule_overdue_fires_late_saying_when_it_was_due(runtime: Runtime) -> None:
    """Item 152: a one-time schedule whose moment passed while the daemon was off or the Mac slept has no next time to
    wait for: it fires late, and its run reads when it was due, where before it was switched off unseen; the run keeps
    the goal alone (item 257)."""
    single: ScheduleRecord = await _schedule(runtime, _once(runtime, "Once", 3600))
    due: float = _planned(single)
    late: float = due + runtime.config.scheduler.misfire_grace_s + 120
    manager: _Starts = _Starts(runtime)
    await Scheduler(runtime, manager).tick(late)
    fired: ScheduleRecord = await runtime.store.get_schedule(single.id)
    zone: ZoneInfo = runtime.schedule_zone
    assert manager.started == [
        f"(Scheduled for {format_local(due, zone)}; it starts late, at {format_local(late, zone)}.)\n\n{GOAL}"
    ]
    assert manager.goals == [GOAL]
    assert (fired.enabled, fired.next_run_at, fired.last_run_at) == (False, None, late)


async def test_a_daily_firing_the_mac_slept_through_runs_late_once(runtime: Runtime) -> None:
    """Item 1204: a daily schedule whose time passed while the Mac slept, by more than the grace but within
    ``catch_up_s``, runs that firing late once, saying so to its run and in its chat's title, and moves on to its next
    time first, so neither a later tick nor a new scheduler (a restart) runs it again."""
    daily: ScheduleRecord = await _schedule(runtime, _cron("Morning", "0 8 * * *"))
    due: float = _planned(daily)
    late: float = due + 2 * 3600
    manager: _Starts = _Starts(runtime)
    async with runtime.bus.subscribe_kinds(frozenset({SCHEDULE_MISSED_EVENT})) as feed:
        await Scheduler(runtime, manager).tick(late)
        await Scheduler(runtime, manager).tick(late + 60)
        told: list[tuple[str, str, str]] = _missed(feed)
    zone: ZoneInfo = runtime.schedule_zone
    assert manager.started == [late_goal(GOAL, due, late, zone)]
    assert manager.goals == [GOAL]
    # Nothing before it was missed, so nothing is told.
    assert told == []
    fired: ScheduleRecord = await runtime.store.get_schedule(daily.id)
    assert fired.enabled and fired.next_run_at == next_firing("0 8 * * *", late, zone)
    assert fired.thread_id is not None
    chat: ThreadRecord = await runtime.store.get_thread(fired.thread_id)
    assert chat.title == f"Morning · {format_local(late, zone)} · late"


async def test_the_newest_missed_firing_runs_and_the_older_are_told_as_missed(runtime: Runtime) -> None:
    """Item 1204: of the firings a repeating schedule missed, the newest runs (late, here) and the older ones are
    told once, by count, in the notice of a missed firing and in the title of the chat the schedule's History lists."""
    every_six: ScheduleRecord = await _schedule(runtime, _cron("Six-hourly", "0 */6 * * *"))
    due: float = _planned(every_six)
    zone: ZoneInfo = runtime.schedule_zone
    newest: float = due + 3 * 6 * 3600
    late: float = newest + 2 * 3600
    manager: _Starts = _Starts(runtime)
    async with runtime.bus.subscribe_kinds(frozenset({SCHEDULE_MISSED_EVENT})) as feed:
        await Scheduler(runtime, manager).tick(late)
        told: list[tuple[str, str, str]] = _missed(feed)
    assert manager.started == [caught_up_goal(GOAL, newest, late, zone, 3)]
    assert "The 3 firings before it were missed" in manager.started[0]
    assert told == [(SYSTEM_RUN_ID, "Six-hourly", missed_status(3, newest, True, zone))]
    fired: ScheduleRecord = await runtime.store.get_schedule(every_six.id)
    assert fired.next_run_at == next_firing("0 */6 * * *", late, zone)
    assert fired.thread_id is not None
    chat: ThreadRecord = await runtime.store.get_thread(fired.thread_id)
    assert chat.title.endswith(" · late, 3 missed before")


def _missed_logs(logs: list[dict[str, object]]) -> list[tuple[object, object, object]]:
    """The ``schedule_missed`` log lines: how many firings, the oldest one's time, and why they did not run."""
    return [
        (entry["missed"], entry["due_at"], entry["reason"]) for entry in logs if entry["event"] == "schedule_missed"
    ]


async def test_slots_an_emergency_stop_skips_after_an_absence_are_logged_as_missed(runtime: Runtime) -> None:
    """Item 3252: one skip after a long absence drops every slot that came due in it; the log names them all as
    missed, where the status and the skipped-in-a-row count name one skip."""
    daily: ScheduleRecord = await _schedule(runtime, _cron("Daily", "0 9 * * *"))
    due: float = _planned(daily)
    stop: Path = failsafe_path()
    await asyncio.to_thread(stop.touch)
    try:
        with capture_logs() as logs:
            await Scheduler(runtime, _Starts(runtime)).tick(due + 3 * 86_400 + 60)
    finally:
        await asyncio.to_thread(stop.unlink)
    skipped: ScheduleRecord = await runtime.store.get_schedule(daily.id)
    assert skipped.last_status == "skipped: the emergency stop is engaged"
    assert _missed_logs(logs) == [(4, due, "emergency_stop")]


async def test_slots_too_late_to_run_are_logged_as_missed(runtime: Runtime) -> None:
    """Item 3252: the firings a long absence leaves too late to run are logged as missed by count, beside the
    notice and the status that already name them."""
    daily: ScheduleRecord = await _schedule(runtime, _cron("Daily", "0 9 * * *"))
    due: float = _planned(daily)
    with capture_logs() as logs:
        await Scheduler(runtime, _Starts(runtime)).tick(due + 2 * 86_400 + 13 * 3600)
    assert _missed_logs(logs) == [(3, due, "overdue")]


async def test_late_firings_start_apart_and_one_left_waiting_survives_a_restart(runtime: Runtime) -> None:
    """Item 1204: several firings found late at one wake start ``CATCH_UP_GAP_S`` apart; one still waiting stays due,
    so a scheduler made anew (a restart) starts it, and each runs once."""
    first: ScheduleRecord = await _schedule(runtime, _cron("First", "0 7 * * *"))
    second: ScheduleRecord = await _schedule(runtime, _cron("Second", "0 7 * * *"))
    third: ScheduleRecord = await _schedule(runtime, _cron("Third", "0 7 * * *"))
    late: float = _planned(first) + 3 * 3600
    manager: _Starts = _Starts(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    await scheduler.tick(late)
    await scheduler.tick(late + CATCH_UP_GAP_S - 1)
    assert len(manager.started) == 1
    await scheduler.tick(late + CATCH_UP_GAP_S)
    assert len(manager.started) == 2
    # The daemon restarts before the third starts: it is still due, and the new scheduler starts it.
    waiting: list[ScheduleRecord] = [
        record
        for record in [await runtime.store.get_schedule(s.id) for s in (first, second, third)]
        if record.next_run_at == _planned(first)
    ]
    assert len(waiting) == 1
    await Scheduler(runtime, manager).tick(late + CATCH_UP_GAP_S + 1)
    await Scheduler(runtime, manager).tick(late + 4 * CATCH_UP_GAP_S)
    assert len(manager.started) == 3
    after: list[ScheduleRecord] = [await runtime.store.get_schedule(s.id) for s in (first, second, third)]
    assert all(_planned(record) > late for record in after)


async def test_a_one_time_schedule_due_under_the_emergency_stop_waits_for_its_release(runtime: Runtime) -> None:
    """Item 152: while the owner's emergency stop is engaged a one-time schedule does not fire, and it is not dropped
    either: it stays due, saying why, and fires once the stop is released."""
    single: ScheduleRecord = await _schedule(runtime, _once(runtime, "Held once", 3600))
    due: float = _planned(single)
    manager: _Starts = _Starts(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    stop: Path = failsafe_path()
    await asyncio.to_thread(stop.touch)
    try:
        await scheduler.tick(due + 5)
        await scheduler.tick(due + 20)
    finally:
        await asyncio.to_thread(stop.unlink)
    held: ScheduleRecord = await runtime.store.get_schedule(single.id)
    assert manager.started == []
    assert (held.enabled, held.next_run_at, held.last_status) == (True, due, "waiting: the emergency stop is engaged")
    await scheduler.tick(due + 35)
    fired: ScheduleRecord = await runtime.store.get_schedule(single.id)
    assert manager.started == [GOAL]
    assert (fired.enabled, fired.next_run_at, fired.last_run_at) == (False, None, due + 35)


@requires_model
@pytest.mark.live
async def test_a_single_schedule_runs_once_in_a_thread_of_its_own(runtime: Runtime, scheduler: Scheduler) -> None:
    created: ScheduleRecord = await _schedule(runtime, _once(runtime, "Pong", 3))
    await scheduler.start()
    finished: ScheduleRecord = await _until_over(runtime, created.id)
    await scheduler.stop()

    assert finished.last_status == "done"
    assert (finished.enabled, finished.next_run_at) == (False, None)
    assert finished.last_run_at is not None and finished.last_run_at >= _planned(created)
    runs: list[RunRecord] = await _runs_in(runtime, finished)
    assert len(runs) == 1
    assert (runs[0].source, runs[0].mode, runs[0].status) == (SCHEDULE_SOURCE, "research", "done")
    assert "pong" in runs[0].result.lower()
    assert finished.thread_id is not None
    thread: ThreadRecord = await runtime.store.get_thread(finished.thread_id)
    assert thread.source == SCHEDULE_SOURCE
    assert thread.title.startswith("Pong · ")


# ------------------------------------------------------------------------------------------- editing


async def test_a_schedule_is_edited_whole_and_keeps_its_history(runtime: Runtime) -> None:
    created: ScheduleRecord = await _schedule(runtime, _cron("Morning", "0 9 * * *"))
    assert created.options == UNSET_OPTIONS
    options: ScheduleOptions = ScheduleOptions(
        model=CHOSEN_REF,
        effort="low",
        speed=None,
        approvals="yolo",
        goal_mode=True,
        timezone=OTHER_ZONE,
        history_runs=None,
        same_chat=None,
        stop_after_failures=None,
        notify=None,
        agent_id=None,
        made_by_run=None,
    )
    edited: ScheduleRecord = await edit_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        created.id,
        ScheduleRequest(
            name="Evening", goal="Say good evening.", cron="30 18 * * 1-5", at=None, mode="task", options=options
        ),
        True,
        time.time(),
    )
    assert (edited.id, edited.created_at) == (created.id, created.created_at)
    assert (edited.name, edited.goal, edited.cron, edited.mode, edited.options) == (
        "Evening",
        "Say good evening.",
        "30 18 * * 1-5",
        "task",
        options,
    )
    # The cron is read in the schedule's own zone, not the configured one.
    zone = named_zone(OTHER_ZONE)
    assert edited.next_run_at is not None
    assert format_local(edited.next_run_at, zone).endswith("18:30")

    # Switched off, a schedule waits for nothing; a one-time moment that is not changed may lie in the past.
    off: ScheduleRecord = await edit_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        created.id,
        ScheduleRequest(
            name="Once", goal="Say hi.", cron=None, at="2031-03-04T05:06", mode="research", options=options
        ),
        False,
        time.time(),
    )
    assert (off.enabled, off.next_run_at, off.cron) == (False, None, None)
    assert off.run_at is not None
    later_than_it: float = off.run_at + 60
    kept: ScheduleRecord = await edit_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        created.id,
        ScheduleRequest(
            name="Renamed", goal="Say hi.", cron=None, at="2031-03-04T05:06", mode="research", options=options
        ),
        False,
        later_than_it,
    )
    assert (kept.name, kept.run_at) == ("Renamed", off.run_at)
    with pytest.raises(ToolExecutionError, match="no run left"):
        await edit_schedule(
            runtime.store,
            runtime.config.scheduler,
            runtime.schedule_zone,
            created.id,
            ScheduleRequest(
                name="Renamed", goal="Say hi.", cron=None, at="2031-03-04T05:06", mode="research", options=options
            ),
            True,
            later_than_it,
        )
    with pytest.raises(ToolInputError, match="unknown time zone"):
        await edit_schedule(
            runtime.store,
            runtime.config.scheduler,
            runtime.schedule_zone,
            created.id,
            _cron("Bad zone", "0 9 * * *").model_copy(
                update={"options": options.model_copy(update={"timezone": "Mars/Base"})}
            ),
            True,
            time.time(),
        )
    with pytest.raises(ConfigError, match="model reference"):
        await _schedule(
            runtime,
            _cron("Bad model", "0 9 * * *").model_copy(
                update={"options": options.model_copy(update={"model": "nonsense"})}
            ),
        )


@requires_chosen
@pytest.mark.live
async def test_a_schedule_starts_its_runs_with_the_mode_model_and_approvals_it_was_given(
    runtime: Runtime, scheduler: Scheduler
) -> None:
    options: ScheduleOptions = ScheduleOptions(
        model=CHOSEN_REF,
        effort=None,
        speed=None,
        approvals="yolo",
        goal_mode=True,
        timezone=OTHER_ZONE,
        history_runs=None,
        same_chat=None,
        stop_after_failures=None,
        notify=None,
        agent_id=None,
        made_by_run=None,
    )
    request: ScheduleRequest = _once(runtime, "Chosen", 3).model_copy(update={"mode": "task", "options": options})
    # The moment was written in the configured zone; read it in the schedule's own zone instead it would move, so give
    # it with its offset.
    moment: datetime = datetime.fromtimestamp(time.time() + 3, tz=runtime.schedule_zone)
    created: ScheduleRecord = await _schedule(runtime, request.model_copy(update={"at": moment.isoformat()}))
    await scheduler.start()
    finished: ScheduleRecord = await _until_over(runtime, created.id)
    await scheduler.stop()

    assert finished.last_status == "done"
    runs: list[RunRecord] = await _runs_in(runtime, finished)
    assert len(runs) == 1
    run: RunRecord = runs[0]
    assert (run.source, run.mode, run.model, run.approvals, run.goal_mode) == (
        SCHEDULE_SOURCE,
        "task",
        CHOSEN_REF,
        "yolo",
        True,
    )
    queued: list[EventRecord] = [
        event for event in await runtime.store.list_events(run.id, 0, 100) if event.kind == "run_queued"
    ]
    assert queued[0].data["models"] == {"steps": CHOSEN_REF}


def _with_short_rests(runtime: Runtime, scheduler: Scheduler, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the loop of ``scheduler`` rest briefly between two ticks, for a test that counts many of them."""
    config: AppConfig = runtime.config.model_copy(
        update={"scheduler": runtime.config.scheduler.model_copy(update={"tick_s": 0.01})}
    )
    monkeypatch.setattr(scheduler, "_runtime", dataclasses.replace(runtime, config=config))


async def test_a_part_of_the_tick_that_only_tends_to_upkeep_never_ends_the_loop(
    runtime: Runtime, scheduler: Scheduler, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 688: a part of the tick that fails at every tick, past the bound of failed ticks, leaves the loop still
    running: only the parts that fire schedules end it."""
    ticks: list[float] = []
    enough: asyncio.Event = asyncio.Event()
    due_schedules = runtime.store.due_schedules

    async def counted(now: float) -> list[ScheduleRecord]:
        ticks.append(now)
        if len(ticks) == FAILED_TICKS_TO_END + 3:
            enough.set()
        return await due_schedules(now)

    async def _roll_up_if_due(now: float) -> None:
        raise StoreError("the daily rollup cannot be read", {})

    monkeypatch.setattr(runtime.store, "due_schedules", counted)
    monkeypatch.setattr(scheduler, "_roll_up_if_due", _roll_up_if_due)
    _with_short_rests(runtime, scheduler, monkeypatch)
    try:
        with capture_logs() as logs:
            loop: asyncio.Task[None] = await scheduler.start()
            async with asyncio.timeout(30):
                await enough.wait()
            assert not loop.done()
            assert scheduler.running()
        failed: list[object] = [entry["part"] for entry in logs if entry["event"] == "scheduler_auxiliary_part_failed"]
        assert failed and set(failed) == {"_roll_up_if_due"}
        assert len(failed) >= FAILED_TICKS_TO_END
        # The same tick called by hand raises nothing: its scheduling parts went well.
        await scheduler.tick(time.time())
    finally:
        await scheduler.stop()


async def test_a_scheduler_whose_ticks_keep_failing_ends_with_their_error(
    runtime: Runtime, scheduler: Scheduler, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed: list[float] = []

    async def always_fails(now: float) -> list[ScheduleRecord]:
        listed.append(now)
        raise StoreError("the database is locked", {})

    monkeypatch.setattr(runtime.store, "due_schedules", always_fails)
    _with_short_rests(runtime, scheduler, monkeypatch)
    # Kept, not printed: twenty tracebacks drawn with their locals took most of the 30 seconds on a busy Mac.
    with capture_logs():
        loop: asyncio.Task[None] = await scheduler.start()
        async with asyncio.timeout(30):
            await asyncio.wait({loop})
    assert len(listed) == FAILED_TICKS_TO_END
    with pytest.raises(ExceptionGroup) as ended:
        await scheduler.stop()
    assert [type(error) for error in ended.value.exceptions] == [StoreError]


async def test_the_emergency_stop_cancels_the_kind_pass_under_way_and_starts_none(runtime: Runtime) -> None:
    """Item 1975: the hourly pass over the notes without a kind asks the fast model; a stop engaged while it works
    cancels it, and none starts while the stop is engaged."""
    scheduler: Scheduler = Scheduler(runtime, _Starts(runtime))
    telling: asyncio.Task[None] = asyncio.create_task(asyncio.sleep(30))
    scheduler._telling_kinds = telling
    stop: Path = failsafe_path()
    await asyncio.to_thread(stop.touch)
    try:
        await scheduler._tell_kinds(time.time())
        await asyncio.wait({telling})
        await scheduler._tell_kinds(time.time() + 7200.0)
    finally:
        await asyncio.to_thread(stop.unlink)
    assert telling.cancelled()
    assert scheduler._telling_kinds is telling


async def test_the_emergency_stop_cancels_the_look_under_way_and_starts_none(runtime: Runtime) -> None:
    """Item 2727: the nightly look at Dot's record honours the emergency stop, as the repair night it replaced: a
    stop engaged while it works cancels it, and none starts while the stop is engaged."""
    scheduler: Scheduler = Scheduler(runtime, _Starts(runtime))
    looking: asyncio.Task[bool] = asyncio.create_task(asyncio.sleep(30, result=True))
    scheduler._looking = looking
    stop: Path = failsafe_path()
    await asyncio.to_thread(stop.touch)
    try:
        await scheduler._look_if_due(time.time())
        await asyncio.wait({looking})
        await scheduler._look_if_due(time.time() + 86_400.0)
    finally:
        await asyncio.to_thread(stop.unlink)
    assert looking.cancelled()
    assert scheduler._looking is looking


async def test_the_plugin_scout_starts_at_its_time_once_never_when_off_and_the_stop_cancels_it(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 711: the scout's night starts once its daily time has passed since the last night, not again while one
    works or before the next day's time, never with [scout] time off; the emergency stop cancels one under way, as it
    cancels the kind pass."""
    nights: list[float] = []
    release: asyncio.Event = asyncio.Event()

    async def night(given: Runtime, now: float) -> ScoutState:
        nights.append(now)
        await release.wait()
        return ScoutState(last_run=now)

    monkeypatch.setattr(scout_service, "night", night)
    # A scheduler made without the daemon's word never starts a night, whatever its clock says.
    plain: Scheduler = Scheduler(runtime, _Starts(runtime))
    plain._scouted_from = 0.0
    await plain._scout_if_due(time.time() + 86_400)
    assert plain._scouting is None and nights == []
    scheduler: Scheduler = Scheduler(runtime, _Starts(runtime), scout=True)
    zone = runtime.schedule_zone
    day: datetime = datetime(2026, 10, 26, tzinfo=zone)
    monkeypatch.setattr(scheduler_runner, "PROCESS_STARTED_AT", day.replace(hour=1).timestamp())
    before: float = day.replace(hour=3, minute=29).timestamp()
    after: float = day.replace(hour=3, minute=31).timestamp()
    await scheduler._scout_if_due(before)
    assert nights == []
    await scheduler._scout_if_due(after)
    await scheduler._scout_if_due(after + 60)
    await asyncio.sleep(0)
    assert nights == [after]
    scouting: asyncio.Task[None] | None = scheduler._scouting
    assert scouting is not None and not scouting.done()
    stop: Path = failsafe_path()
    await asyncio.to_thread(stop.touch)
    try:
        await scheduler._scout_if_due(after + 120)
        await asyncio.wait({scouting})
    finally:
        await asyncio.to_thread(stop.unlink)
    assert scouting.cancelled()
    switched_off: Runtime = dataclasses.replace(
        runtime,
        config=runtime.config.model_copy(update={"scout": runtime.config.scout.model_copy(update={"time": "off"})}),
    )
    off: Scheduler = Scheduler(switched_off, _Starts(switched_off), scout=True)
    await off._scout_if_due(after)
    assert off._scouting is None and nights == [after]
    release.set()


async def test_a_look_now_under_way_at_the_scouts_time_is_that_nights_look(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review of the seventh push: at the scout's time the scheduler queued a second whole night behind a Look now
    the owner had started a minute before, which waited for its lock and then looked at everything again."""
    nights: list[float] = []

    async def night(given: Runtime, now: float) -> ScoutState:
        nights.append(now)
        return ScoutState(last_run=now)

    monkeypatch.setattr(scout_service, "night", night)
    scheduler: Scheduler = Scheduler(runtime, _Starts(runtime), scout=True)
    day: datetime = datetime(2026, 10, 26, tzinfo=runtime.schedule_zone)
    monkeypatch.setattr(scheduler_runner, "PROCESS_STARTED_AT", day.replace(hour=1).timestamp())
    after: float = day.replace(hour=3, minute=31).timestamp()
    async with scout_service._lock(runtime):
        await scheduler._scout_if_due(after)
    assert scheduler._scouting is None
    await scheduler._scout_if_due(after + 600)
    assert scheduler._scouting is None and nights == []


async def test_the_daily_jobs_catch_up_a_slot_the_daemon_was_off_for_once(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The scheduler's own daily jobs anchor to their last run, as the health report does: a slot that passed while
    the daemon was off is caught up once at the restart after it, not forgotten. A job that has never run anchors
    to the process start instead, so a first start after the slot waits for the next one."""
    nights: list[float] = []
    looks: list[float] = []
    checks: list[float] = []

    async def night(given: Runtime, now: float) -> ScoutState:
        nights.append(now)
        return ScoutState(last_run=now)

    async def look(given: Runtime, now: float, running_since: float) -> Book:
        looks.append(now)
        return Book(problems=(), looked_at=now)

    async def check(
        given: Runtime, before: UpdatesState | None, now: float, idle: Callable[[], Awaitable[bool]]
    ) -> UpdatesState | None:
        checks.append(now)
        return before

    monkeypatch.setattr(scout_service, "night", night)
    monkeypatch.setattr(scheduler_runner, "look", look)
    monkeypatch.setattr(scheduler_runner, "check_and_install", check)
    config = runtime.config.model_copy(
        update={
            "scout": runtime.config.scout.model_copy(update={"time": "03:30"}),
            "repair": runtime.config.repair.model_copy(update={"time": "05:30"}),
            "updates": runtime.config.updates.model_copy(update={"time": "04:30"}),
        }
    )
    given: Runtime = dataclasses.replace(runtime, config=config)
    day: datetime = datetime(2026, 10, 26, tzinfo=runtime.schedule_zone)
    restart: float = day.replace(hour=6).timestamp()
    monkeypatch.setattr(scheduler_runner, "PROCESS_STARTED_AT", restart)
    # None of the three has ever run: the restart after today's slots starts none of them.
    first: Scheduler = Scheduler(given, _Starts(given), scout=True)
    await first._scout_if_due(restart)
    await first._look_if_due(restart)
    await first._update_programs_if_due(restart)
    assert nights == [] and looks == [] and checks == []
    # Each last ran three days ago, and the daemon was off across the slots since: the restart catches each up
    # once, and the two older slots of each that collapse into that catch-up are logged as missed, as a schedule's
    # are (item 3252).
    yesterday: datetime = day - timedelta(days=3)
    await scout_service.save(runtime.store, ScoutState(last_run=yesterday.replace(hour=3, minute=31).timestamp()))
    await runtime.store.kv_set(
        BOOK_KEY, Book(problems=(), looked_at=yesterday.replace(hour=5, minute=31).timestamp()).model_dump_json()
    )
    await asyncio.to_thread(
        write_state,
        state_path(),
        UpdatesState(checked_at=yesterday.replace(hour=4, minute=31).timestamp(), programs=[], pinned=[]),
    )
    try:
        scheduler: Scheduler = Scheduler(given, _Starts(given), scout=True)
        with capture_logs() as logs:
            for _ in range(2):
                await scheduler._scout_if_due(restart)
                await scheduler._look_if_due(restart)
                await scheduler._update_programs_if_due(restart)
                for task in (scheduler._scouting, scheduler._looking, scheduler._updating):
                    if task is not None:
                        await task
        assert nights == [restart] and len(looks) == 1 and checks == [restart]
        missed: list[tuple[object, object]] = [
            (entry["job"], entry["missed"]) for entry in logs if entry["event"] == "daily_job_missed"
        ]
        assert sorted(missed) == [("plugin_scout", 2), ("program_update", 2), ("repair_look", 2)]
    finally:
        await asyncio.to_thread(state_path().unlink, True)


class _ChatBusy(_Starts):
    """Refuses every firing as a busy chat refuses it: a run works in it already (item 723)."""

    async def start_firing(self, *args: object, **kwargs: object) -> RunRecord:
        raise RunConflict("a run is already active on this thread", {"thread_id": "thr_busy"})


async def test_a_firing_whose_chat_turns_busy_as_it_starts_waits_due_and_starts_when_the_chat_is_free(
    runtime: Runtime,
) -> None:
    """Item 723: the owner's LinkedIn schedule read "failed to start: a run is already active on this thread", grey,
    when its chat was busy with the owner's own message. Item 1951: the firing is no failure and no skip either (66 of
    them in a week, the weekly ones lost): the claim is taken back, so it is still due, says it waits, and starts its
    run, once, when the chat is free."""
    record: ScheduleRecord = await _schedule(runtime, _cron("Busy chat", "*/5 * * * *"))
    due: float = _planned(record)
    await Scheduler(runtime, _ChatBusy(runtime)).tick(due + 1)
    waiting: ScheduleRecord = await runtime.store.get_schedule(record.id)
    assert waiting.last_status == BUSY_STATUS
    assert waiting.enabled and waiting.next_run_at == due and waiting.skipped_in_row == 0
    assert await firing_failure(runtime.store, record.id) is None
    runs: Scheduler = Scheduler(runtime, _Starts(runtime))
    try:
        await runs.tick(due + 2)
        finished: ScheduleRecord = await _until_over(runtime, record.id)
    finally:
        await runs.drain()
    assert finished.last_status == "done" and finished.next_run_at is not None and finished.next_run_at > due
    assert len(await _runs_in(runtime, finished)) == 1


async def test_firings_that_come_due_behind_a_run_in_their_chat_queue_as_one_and_start_when_it_ends(
    runtime: Runtime,
) -> None:
    """Item 1951: schedules sharing a chat skipped each other. A firing due while a run works in the chat it goes on in
    starts nothing and stays due; the firings that come due meanwhile collapse into it (one waits, never a pile); it
    starts, once, at the first tick after that run ended; and a schedule that makes its chat each time waits for
    nobody."""
    own: ScheduleRequest = _cron("Behind a run", "*/5 * * * *").model_copy(
        update={"options": UNSET_OPTIONS.model_copy(update={"same_chat": True})}
    )
    record: ScheduleRecord = await _schedule(runtime, own)
    due: float = _planned(record)
    store: Store = runtime.store
    thread: ThreadRecord = await store.create_thread("Shared chat", SCHEDULE_SOURCE)
    other: RunRecord = await store.create_run(
        thread.id, "Another schedule's task", "research", f"ollama:{MODEL}", None, SCHEDULE_SOURCE, "medium",
        "standard", None, "ask", False, None, None,
    )  # fmt: skip
    await store.record_schedule_hand_run(record.id, due - 600, thread.id, other.id)
    assert await store.chat_has_working_run(thread.id)
    manager: _Starts = _Starts(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    try:
        for ticked in (due + 1, due + 301, due + 601):
            await scheduler.tick(ticked)
            waiting: ScheduleRecord = await store.get_schedule(record.id)
            assert (waiting.last_status, waiting.next_run_at, waiting.skipped_in_row) == (BUSY_STATUS, due, 0)
        assert manager.started == []
        await store.finish_run(other.id, "done", "pong")
        await scheduler.tick(due + 602)
        finished: ScheduleRecord = await _until_over(runtime, record.id)
    finally:
        await scheduler.drain()
    assert len(manager.started) == 1
    assert finished.last_status == "done" and finished.next_run_at is not None and finished.next_run_at > due + 602
    assert finished.thread_id == thread.id


async def test_a_schedule_that_makes_its_chat_each_time_does_not_wait_for_the_chat_of_its_last_firing(
    runtime: Runtime,
) -> None:
    """Item 1951: only a firing that goes on in a chat waits for a run in it."""
    record: ScheduleRecord = await _schedule(runtime, _cron("Own chat", "*/5 * * * *"))
    due: float = _planned(record)
    store: Store = runtime.store
    thread: ThreadRecord = await store.create_thread("Last firing", SCHEDULE_SOURCE)
    working: RunRecord = await store.create_run(
        thread.id, "The owner's message", "research", f"ollama:{MODEL}", None, "ui", "medium",
        "standard", None, "ask", False, None, None,
    )  # fmt: skip
    await store.record_schedule_hand_run(record.id, due - 600, thread.id, working.id)
    manager: _Starts = _Starts(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    try:
        await scheduler.tick(due + 1)
        finished: ScheduleRecord = await _until_over(runtime, record.id)
    finally:
        await scheduler.drain()
    assert len(manager.started) == 1 and finished.thread_id != thread.id


async def test_a_tick_keeps_each_whole_day_not_kept_once_an_hour_in_the_table_and_beside_the_copies(
    runtime: Runtime,
) -> None:
    """Item 2304: the scheduler's tick starts the pass of the daily numbers at most once an hour; it keeps yesterday,
    whose run is in the store, in the table and in the file beside the database's copies."""
    zone: ZoneInfo = runtime.schedule_zone
    now: float = time.time()
    yesterday: date = local_day(now, zone) - timedelta(days=1)
    thread = await runtime.store.create_thread("Yesterday's chat", "ui")
    run = await runtime.store.create_run(
        thread.id, "Do it", "task", "ollama:m", None, "ui", "medium", "standard", None, "ask", False, None, None, None
    )
    noon: float = datetime(yesterday.year, yesterday.month, yesterday.day, 12, tzinfo=zone).timestamp()
    await runtime.store._db.execute("UPDATE runs SET created_at = ? WHERE id = ?", (noon, run.id))
    # The ticks of the tests before kept their days, at their own clocks: this one starts from none.
    await runtime.store._db.execute("DELETE FROM daily_metrics")
    await runtime.store._db.commit()
    path: Path = metrics_path(runtime.config.store)
    await asyncio.to_thread(path.unlink, True)
    scheduler: Scheduler = Scheduler(runtime, _Starts(runtime))
    await scheduler._roll_up_if_due(now)
    first: asyncio.Task[None] | None = scheduler._rolling
    assert first is not None
    await asyncio.wait({first})
    assert await runtime.store.last_metrics_day() == yesterday.isoformat()
    kept = [row for row in await runtime.store.daily_metrics(yesterday.isoformat()) if row.name == "runs"]
    assert next(row.n for row in kept if row.dim == "") >= 1
    assert yesterday.isoformat() in {row.day for row in await asyncio.to_thread(read_metrics, path)}
    await scheduler._roll_up_if_due(now + 60.0)
    assert scheduler._rolling is first


async def test_the_programs_are_checked_at_their_time_and_installed_only_while_dot_is_idle(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2488: the daemon's scheduler alone checks the programs Dot runs once ``[updates] time`` has passed, and a
    restart waits for that work; between checks it installs what the last check found due only while no run works and
    the emergency stop is not engaged."""
    checks: list[UpdatesState | None] = []
    installs: list[UpdatesState] = []
    release: asyncio.Event = asyncio.Event()

    async def check(
        given: Runtime, before: UpdatesState | None, now: float, idle: Callable[[], Awaitable[bool]]
    ) -> UpdatesState | None:
        checks.append(before)
        await release.wait()
        return before

    async def install(given: Runtime, state: UpdatesState, idle: Callable[[], Awaitable[bool]]) -> UpdatesState:
        installs.append(state)
        return state

    monkeypatch.setattr(scheduler_runner, "check_and_install", check)
    monkeypatch.setattr(scheduler_runner, "install_programs", install)
    plain: Scheduler = Scheduler(runtime, _Starts(runtime))
    await plain._update_programs_if_due(time.time() + 86_400)
    assert plain._updating is None and checks == []
    scheduler: Scheduler = Scheduler(runtime, _Starts(runtime), scout=True)
    day: datetime = datetime(2026, 10, 26, tzinfo=runtime.schedule_zone)
    monkeypatch.setattr(scheduler_runner, "PROCESS_STARTED_AT", day.replace(hour=1).timestamp())
    await scheduler._update_programs_if_due(day.replace(hour=4, minute=29).timestamp())
    assert checks == []
    after: float = day.replace(hour=4, minute=31).timestamp()
    await scheduler._update_programs_if_due(after)
    await asyncio.sleep(0)
    assert checks == [None]
    assert scheduler.night_work() == ("program_update",)
    # Its own work does not keep Dot from being idle for it.
    assert await scheduler._idle_for_updates()
    release.set()
    updating: asyncio.Task[None] | None = scheduler._updating
    assert updating is not None
    await asyncio.wait({updating})
    due_state: UpdatesState = UpdatesState(
        checked_at=after,
        programs=[
            ProgramRecord(
                check=ProgramCheck(
                    program="opencode",
                    path="/p/opencode",
                    install=None,
                    installed="1.19.5",
                    newest="1.19.6",
                    state="newer",
                    why="1.19.6 is out",
                ),
                failed_version="",
                last="",
                last_at=0.0,
            )
        ],
        pinned=[],
    )
    await asyncio.to_thread(write_state, state_path(), due_state)
    stop: Path = failsafe_path()
    try:
        monkeypatch.setattr(scheduler._manager, "active_run_ids", lambda: ["run-at-work"])
        await scheduler._update_programs_if_due(after + 60)
        monkeypatch.setattr(scheduler._manager, "active_run_ids", list)
        await asyncio.to_thread(stop.touch)
        await scheduler._update_programs_if_due(after + 60)
        await asyncio.to_thread(stop.unlink)
        assert installs == []
        await scheduler._update_programs_if_due(after + 60)
        installing: asyncio.Task[None] | None = scheduler._updating
        assert installing is not None
        await asyncio.wait({installing})
        assert installs == [due_state]
    finally:
        await asyncio.to_thread(state_path().unlink, True)
        await asyncio.to_thread(stop.unlink, True)


async def test_a_state_of_the_updates_that_cannot_be_read_starts_nothing_and_is_logged_once(runtime: Runtime) -> None:
    """Item 2488's review: a ``state.json`` that cannot be read starts no check over it (``dotx doctor`` says so), and
    the scheduler logs it once, not at every tick."""
    scheduler: Scheduler = Scheduler(runtime, _Starts(runtime), scout=True)
    await asyncio.to_thread(state_path().parent.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(state_path().write_text, "{not json", "utf-8")
    try:
        with capture_logs() as logs:
            for tick in range(3):
                await scheduler._update_programs_if_due(time.time() + tick)
        assert scheduler._updating is None
        assert [entry["event"] for entry in logs if entry["event"] == "updates_state_unreadable"] == [
            "updates_state_unreadable"
        ]
    finally:
        await asyncio.to_thread(state_path().unlink, True)


def _firecrawl_by_cargo(folder: Path) -> str:
    """A ``firecrawl-local`` 0.1.0 that cargo installed under ``folder/cargo`` and a stand-in ``cargo`` that writes
    what it was asked to ``folder/cargo.log``; the login shell's ``PATH`` that finds both."""
    tools: Path = folder / "tools"
    root: Path = folder / "cargo"
    for path, text in (
        (tools / "cargo", f"#!/bin/sh\necho \"$@\" >> '{folder / 'cargo.log'}'\n"),
        (root / "bin" / "firecrawl-local", "#!/bin/sh\necho firecrawl-local 0.1.0\n"),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)
    (root / ".crates.toml").write_text('[v1]\n"firecrawl-local 0.1.0" = ["firecrawl-local"]\n', encoding="utf-8")
    return os.pathsep.join([str(tools), str(root / "bin"), "/usr/bin", "/bin"])


async def test_an_update_whose_kept_copy_fails_is_recorded_told_and_not_started_again(
    runtime: Runtime, tmp_path: Path
) -> None:
    """Item 2488's review: when the copy of the program to ``updates/kept/`` before a ``cargo install`` fails (a full
    disk, a bad mode), the update is a failed outcome: the state records the version as failed, the owner is told with
    the error, and the next idle tick starts no install of it again."""
    login_path: str = await asyncio.to_thread(_firecrawl_by_cargo, tmp_path)
    mac: Runtime = dataclasses.replace(runtime, program_env={**runtime.program_env, "PATH": login_path})
    now: Installed | None = await installed_now(FIRECRAWL_LOCAL, mac.config, mac.program_env)
    assert now is not None and now.installed == "0.1.0"
    day: datetime = datetime(2026, 10, 26, tzinfo=runtime.schedule_zone)
    after: float = day.replace(hour=4, minute=31).timestamp()
    record: ProgramRecord = ProgramRecord(
        check=ProgramCheck(
            program="firecrawl_local",
            path=now.path,
            install=now.install,
            installed="0.1.0",
            newest="0.2.0",
            state="newer",
            why="0.2.0 is out",
        ),
        failed_version="",
        last="",
        last_at=0.0,
    )
    await asyncio.to_thread(write_state, state_path(), UpdatesState(checked_at=after, programs=[record], pinned=[]))
    # A file where the folder of the kept programs goes: the copy cannot make it.
    kept: Path = updates_dir() / "kept"
    await asyncio.to_thread(kept.write_text, "not a folder", "utf-8")
    scheduler: Scheduler = Scheduler(mac, _Starts(mac), scout=True)
    try:
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
            await scheduler._update_programs_if_due(after + 60)
            installing: asyncio.Task[None] | None = scheduler._updating
            assert installing is not None
            await asyncio.wait({installing})
            told: list[EventRecord] = [feed.queue.get_nowait() for _ in range(feed.queue.qsize())]
        assert [(event.data["title"], event.data["subject"]) for event in told] == [
            ("A program could not be updated", "firecrawl_local")
        ]
        text: str = str(told[0].data["text"])
        assert text.startswith("Firecrawl Local was not updated to 0.2.0: the update stopped on an error.")
        assert "Error: " in text
        saved: UpdatesState | None = await asyncio.to_thread(read_state, state_path())
        assert saved is not None
        assert [(row.check.state, row.failed_version) for row in saved.programs] == [("failed_before", "0.2.0")]
        # The next tick reads that state and starts nothing; cargo was never asked.
        await scheduler._update_programs_if_due(after + 120)
        assert scheduler._updating is installing
        assert not await asyncio.to_thread((tmp_path / "cargo.log").exists)
    finally:
        await asyncio.to_thread(state_path().unlink, True)
        await asyncio.to_thread(kept.unlink, True)


# ------------------------------------------------------------------------------------ fired once (item 3660)


async def test_a_run_by_hand_while_a_due_firing_is_being_weighed_starts_no_second_run(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3660: the firing claimed its start only after it had looked whether its chat is busy, so Run now could start
    a run during that look and the firing then started another."""
    own: ScheduleRequest = _cron("Raced", "*/5 * * * *").model_copy(
        update={"options": UNSET_OPTIONS.model_copy(update={"same_chat": True})}
    )
    record: ScheduleRecord = await _schedule(runtime, own)
    due: float = _planned(record)
    store: Store = runtime.store
    thread: ThreadRecord = await store.create_thread("Raced chat", SCHEDULE_SOURCE)
    earlier: RunRecord = await store.create_run(
        thread.id, "An earlier task", "research", f"ollama:{MODEL}", None, SCHEDULE_SOURCE, "medium",
        "standard", None, "ask", False, None, None,
    )  # fmt: skip
    await store.finish_run(earlier.id, "done", "pong")
    await store.record_schedule_hand_run(record.id, due - 600, thread.id, earlier.id)
    looking: asyncio.Event = asyncio.Event()
    answer: asyncio.Event = asyncio.Event()
    look: Callable[[str], Awaitable[bool]] = store.chat_has_working_run

    async def slow_look(thread_id: str) -> bool:
        looking.set()
        await answer.wait()
        return await look(thread_id)

    monkeypatch.setattr(store, "chat_has_working_run", slow_look)
    manager: _Starts = _Starts(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    try:
        ticking: asyncio.Task[None] = asyncio.create_task(scheduler.tick(due + 1))
        await asyncio.wait_for(looking.wait(), RUN_TIMEOUT_S)
        by_hand: list[RunRecord | BaseException] = await asyncio.gather(
            scheduler.fire_by_hand(record.id, due + 1), return_exceptions=True
        )
        answer.set()
        await ticking
    finally:
        await scheduler.drain()
    assert len(manager.started) == 1, manager.started
    assert isinstance(by_hand[0], RunConflict), by_hand


async def test_an_edit_that_keeps_the_times_keeps_a_due_firing(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3660: every edit computed the next run anew, so a change of the name dropped a firing that was due and
    held. Another cron or time zone still computes it anew."""
    created: ScheduleRecord = await _schedule(runtime, _cron("Held", "0 9 * * *"))
    held: float = time.time() - 120
    await runtime.store.set_schedule_enabled(created.id, True, held)

    async def edited(request: ScheduleRequest) -> float:
        changed: ScheduleRecord = await edit_schedule(
            runtime.store,
            runtime.config.scheduler,
            runtime.schedule_zone,
            created.id,
            request,
            True,
            time.time(),
        )
        return _planned(changed)

    assert await edited(_cron("Held, renamed", "0  9 * * *")) == held
    assert await edited(_cron("Held, later", "0 10 * * *")) > time.time()
    await runtime.store.set_schedule_enabled(created.id, True, held)
    zoned: ScheduleOptions = UNSET_OPTIONS.model_copy(update={"timezone": OTHER_ZONE})
    assert await edited(_cron("Held, elsewhere", "0 10 * * *").model_copy(update={"options": zoned})) > time.time()
    # A firing claimed while the edit was being checked moved the schedule on, and the edit does not move it back.
    write = runtime.store.update_schedule
    claimed: float = time.time() + 7200

    async def fires_meanwhile(*args: object) -> ScheduleRecord:
        await runtime.store.set_schedule_enabled(created.id, True, claimed)
        return await write(*args)  # type: ignore[arg-type]  # passed through as the edit gave them

    await runtime.store.set_schedule_enabled(created.id, True, held)
    monkeypatch.setattr(runtime.store, "update_schedule", fires_meanwhile)
    same: ScheduleRequest = _cron("Held, raced", "0 10 * * *").model_copy(update={"options": zoned})
    assert await edited(same) == claimed


async def test_unreadable_records_of_failures_and_tries_are_set_aside_and_every_due_schedule_fires(
    runtime: Runtime,
) -> None:
    """Item 3660: an unreadable record failed every tick, the daemon ended after twenty, a restart too."""
    first: ScheduleRecord = await _schedule(runtime, _cron("First", "0 9 * * *"))
    second: ScheduleRecord = await _schedule(runtime, _cron("Second", "0 10 * * *"))
    for record in (first, second):
        await runtime.store.set_schedule_enabled(record.id, True, time.time() - 1)
    await runtime.store.kv_set(SCHEDULE_FAILURES_KEY, '{"schedules":3}')
    await runtime.store.kv_set(SCHEDULE_RETRIES_KEY, "not a record")
    manager: _Starts = _Starts(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    with capture_logs() as logs:
        try:
            await scheduler.start()
            for record in (first, second):
                await _until_over(runtime, record.id)
            assert scheduler.running()
        finally:
            await scheduler.stop()
            await scheduler.drain()
    assert len(manager.started) == 2
    assert await runtime.store.kv_get(f"{SCHEDULE_FAILURES_KEY}.unreadable") == '{"schedules":3}'
    assert await runtime.store.kv_get(f"{SCHEDULE_RETRIES_KEY}.unreadable") == "not a record"
    assert parse_failures(await runtime.store.kv_get(SCHEDULE_FAILURES_KEY)).schedules == {}
    assert (await retries_stored(runtime.store)).pending == {}
    moved: list[str] = [entry["key"] for entry in logs if entry["event"] == "schedule_record_unreadable"]
    assert sorted(moved) == [SCHEDULE_FAILURES_KEY, SCHEDULE_RETRIES_KEY]


async def test_the_failures_and_tries_of_a_schedule_go_with_it(runtime: Runtime) -> None:
    """Item 3660: what was kept of a deleted schedule stayed for good. Removing one drops it, and a start drops what an
    earlier process left of schedules that are gone. A try still waiting stays for the scheduler to tell of at its time
    (item 3685), which then drops it."""
    removed: ScheduleRecord = await _schedule(runtime, _cron("Removed", "0 9 * * *"))
    stays: ScheduleRecord = await _schedule(runtime, _cron("Stays", "0 10 * * *"))
    waiting: PendingRetry = PendingRetry(from_run_id="run_1", why="stalled", due_at=time.time() + 3600, ended_at=0.0)

    async def keep(schedule_id: str) -> None:
        await record_firing_failure(runtime.store, schedule_id, time.time(), "broke")
        await queue_stored(runtime.store, schedule_id, waiting)

    async def kept() -> tuple[set[str], set[str]]:
        failures: FiringFailures = parse_failures(await runtime.store.kv_get(SCHEDULE_FAILURES_KEY))
        return set(failures.schedules), set((await retries_stored(runtime.store)).pending)

    await runtime.store.kv_delete(SCHEDULE_FAILURES_KEY)
    await runtime.store.kv_delete(SCHEDULE_RETRIES_KEY)
    for schedule_id in (removed.id, stays.id):
        await keep(schedule_id)
    await remove_schedule(runtime.store, removed.id)
    assert await kept() == ({stays.id}, {stays.id, removed.id})
    await keep("sch_gone")
    scheduler: Scheduler = Scheduler(runtime, _Starts(runtime))
    await scheduler.start()
    await scheduler.stop()
    assert await kept() == ({stays.id}, {stays.id, removed.id, "sch_gone"})
    await scheduler.tick(time.time() + 3601)
    assert removed.id not in (await kept())[1] and "sch_gone" not in (await kept())[1]


async def test_a_firing_after_a_slow_check_is_judged_at_its_own_time(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3685: the due schedules fired one after another with the tick's time read once, so one behind a slow check
    took an old time: its next run was already past, and it fired again at once."""
    slow: ScheduleRecord = await _schedule(runtime, _cron("Slow check", "*/5 * * * *"))
    behind: ScheduleRecord = await _schedule(runtime, _cron("Behind it", "*/5 * * * *"))
    checked: ScheduleOptions = slow.options.model_copy(update={"precheck": "slow.sh"})
    await runtime.store.update_schedule(slow.id, slow.name, slow.cron, None, slow.goal, slow.mode, checked, True, None)
    real: Callable[[], float] = time.time
    passed: list[float] = [0.0]
    monkeypatch.setattr(time, "time", lambda: real() + passed[0])

    async def takes_ten_minutes(*args: object) -> CheckVerdict:
        passed[0] += 600.0
        return CheckVerdict(wake=True, output="", took_s=600.0)

    monkeypatch.setattr("dotagent.scheduler.runner.run_check", takes_ten_minutes)
    began: float = real()
    await runtime.store.set_schedule_enabled(slow.id, True, began - 2)
    await runtime.store.set_schedule_enabled(behind.id, True, began - 1)
    manager: _Starts = _Starts(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    try:
        with capture_logs() as logs:
            await scheduler.tick(began)
        for record in (slow, behind):
            fired: ScheduleRecord = await runtime.store.get_schedule(record.id)
            assert fired.last_run_at is not None and fired.last_run_at >= began + 600, fired
            assert _planned(fired) > began + 600, fired
        # The second one's window is of the later time too: it takes the newest slot due by then, not the one the tick
        # found due.
        taken: list[float] = [
            entry["newest_due_at"]
            for entry in logs
            if entry["event"] == "schedule_missed" and entry["schedule_id"] == behind.id
        ]
        assert len(taken) == 1 and taken[0] > began, logs
        await _until_over(runtime, slow.id)
        await _until_over(runtime, behind.id)
        await scheduler.drain()
        await scheduler.tick(time.time())
        assert len(manager.started) == 2, manager.started
    finally:
        await scheduler.drain()
