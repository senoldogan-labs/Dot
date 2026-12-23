"""A schedule's task tried once more on its own (item 1206), in the real store, manager and scheduler with a scripted
model: a task a crash cut is tried once, and the try, cut in its turn, is not tried again but told; a task a passing
error of the model service ended is tried once; a task that sent something out is never tried, and the owner is told;
a task the Claude plan's limit stopped starts again after the reset, not before; and the try is a run of the schedule's
own source, which nobody watches, so that its messages go to the review model as a firing's do. A try is not started
for a schedule edited, switched off or removed since its task ran, is kept while its chat is busy, and is not lost by a
failure after its task ended (item 3685)."""

import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from secrets import token_hex

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.owners import RunOwner
from dotagent.agent.resume import RESUME_SOURCE, RESUMED_EVENT
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ClaudePlanLimitError, ProviderTransportError, RunConflict
from dotagent.core.paths import run_owners_dir
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.events import Subscription
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.scheduler.plans import (
    UNSET_OPTIONS,
    ScheduleRequest,
    create_schedule,
    disable_schedule,
    edit_schedule,
    remove_schedule,
)
from dotagent.scheduler.recovery import (
    AFTER_RESET_S,
    RETRY_AFTER_S,
    SCHEDULE_RETRY_EVENT,
    ScheduleRetries,
    retries_stored,
)
from dotagent.scheduler.runner import BUSY_STATUS, Scheduler
from dotagent.server import UI_SOURCE
from dotagent.store.endings import RESULT_RESTARTED
from dotagent.store.models import NO_PICKS, EventRecord, QueuedMessage, RunRecord, ScheduleRecord, ThreadRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

WAIT_S: float = 60.0
GOAL: str = "Collect the figures of the night."
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WORKING: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 3", "timeout_s": 13}),)
)
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)
)


class _Failing(ScriptedProvider):
    """A scripted model whose first reply fails with ``error``: a model service that broke off, or a plan's limit."""

    def __init__(self, name: str, turns: Sequence[ScriptedTurn], error: Exception) -> None:
        super().__init__(name, turns)
        self._error: Exception | None = error

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        error: Exception | None = self._error
        if error is not None:
            self._error = None
            raise error
        return await super().complete(request, sink)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _config() -> AppConfig:
    """The eval configuration, with a model out of reach not waited for: its error ends the run at once."""
    config: AppConfig = eval_config(load_default_config())
    return config.model_copy(update={"agent": config.agent.model_copy(update={"model_wait_s": 0.0})})


@asynccontextmanager
async def _scheduling(
    login_env: dict[str, str], provider: ScriptedProvider
) -> AsyncIterator[tuple[Runtime, RunManager, Scheduler]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(_config(), login_env)
        try:
            await runtime.router.register(_PROVIDER, provider)
            manager: RunManager = RunManager(runtime)
            scheduler: Scheduler = Scheduler(runtime, manager)
            try:
                yield runtime, manager, scheduler
            finally:
                await scheduler.stop()
                await manager.shutdown()
                await scheduler.drain()
        finally:
            await close_runtime(runtime)


async def _schedule(runtime: Runtime) -> ScheduleRecord:
    """A schedule that fires once a year (on 1 January at 09:00), in a chat of its own each time: none of its firings
    comes within the minutes a test ticks through, but on that morning."""
    return await create_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        ScheduleRequest(name="Digest", goal=GOAL, cron="0 9 1 1 *", at=None, mode="task", options=UNSET_OPTIONS),
        time.time(),
        None,
    )


async def _crashed_firing(runtime: Runtime, steps: Sequence[EventRecord]) -> tuple[ScheduleRecord, RunRecord]:
    """A schedule whose firing, in a chat of its own, a crash of Dot cut while it ran, as the next start finds it:
    the run closed as one a crash cut (``RunManager.recover``) and the schedule still saying ``running``. ``steps``
    are the results of its steps, written to its record."""
    store = runtime.store
    schedule: ScheduleRecord = await _schedule(runtime)
    chat: ThreadRecord = await store.create_thread("Digest · firing", SCHEDULE_SOURCE)
    await store.link_schedule_thread(chat.id, schedule.id)
    cut: RunRecord = await store.create_run(
        chat.id, GOAL, "task", SCRIPTED_MODEL, None, SCHEDULE_SOURCE, "medium", "standard", None, "yolo", False,
        None, None
    )  # fmt: skip
    await store.record_schedule_hand_run(schedule.id, time.time(), chat.id, cut.id)
    for step in steps:
        await store.add_event(cut.id, step.kind, step.data)
    await store.end_run(cut.id, "failed", RESULT_RESTARTED, {"status": "failed", "result": RESULT_RESTARTED})
    await store.set_schedule_status(schedule.id, "running")
    return await store.get_schedule(schedule.id), cut


def _told(feed: Subscription) -> list[EventRecord]:
    return [feed.queue.get_nowait() for _ in range(feed.queue.qsize())]


async def _schedule_runs(runtime: Runtime, schedule: ScheduleRecord) -> list[RunRecord]:
    """The runs of the schedule's chats, oldest first: each test's store holds that one schedule, so its own runs."""
    assert len(await runtime.store.list_schedules()) == 1, schedule.id
    runs: list[RunRecord] = await runtime.store.list_runs(50, None)
    return sorted((run for run in runs if run.source == SCHEDULE_SOURCE), key=lambda run: run.created_at)


async def _wait_ended(runtime: Runtime, manager: RunManager, scheduler: Scheduler, run_id: str) -> RunRecord:
    async with asyncio.timeout(WAIT_S):
        await manager.wait(run_id)
        await scheduler.drain()
    return await runtime.store.get_run(run_id)


async def test_a_task_a_crash_cut_is_tried_once_and_its_cut_try_is_told(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [_WORKING, _FINISH])) as (runtime, manager, sched):
        store = runtime.store
        schedule, cut = await _crashed_firing(runtime, ())
        await sched.start()
        waiting: ScheduleRetries = await retries_stored(store)
        assert waiting.pending[schedule.id].from_run_id == cut.id
        assert waiting.pending[schedule.id].why == "cut_off"
        assert (await store.get_schedule(schedule.id)).last_status.startswith("retrying at ")
        # Not before its time.
        await sched.tick(time.time())
        assert [run.id for run in await _schedule_runs(runtime, schedule)] == [cut.id]
        await sched.tick(time.time() + RETRY_AFTER_S + 1)
        runs: list[RunRecord] = await _schedule_runs(runtime, schedule)
        assert len(runs) == 2, runs
        try_run: RunRecord = runs[1]
        # The try is the schedule's own run, which nobody watches: its messages go to the review model.
        assert try_run.source == SCHEDULE_SOURCE
        assert manager._handles[try_run.id].gate.owner_there is False
        marked: EventRecord | None = await store.last_event(try_run.id, SCHEDULE_RETRY_EVENT)
        assert marked is not None and marked.data["from_run_id"] == cut.id and marked.data["why"] == "cut_off"
        chat: ThreadRecord = await store.get_thread(try_run.thread_id)
        assert chat.title.endswith(" · retry"), chat.title
        assert (await retries_stored(store)).pending == {}
        # The try's chat is the schedule's last, where the next start looks for a run a crash cut.
        assert (await store.get_schedule(schedule.id)).thread_id == try_run.thread_id
        # Dot stops while the try works: the try is not tried again, and the owner is told.
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
            await sched.stop()
            await manager.shutdown()
            await sched.drain()
            told: list[EventRecord] = _told(feed)
        assert (await store.get_run(try_run.id)).status == "cancelled"
        assert (await retries_stored(store)).pending == {}
        assert [event.data["url"] for event in told] == [f"#/runs/{try_run.id}"]
        assert "itself the one try again" in str(told[0].data["text"])
        assert (await store.get_schedule(schedule.id)).last_status.startswith("not tried again: ")


async def test_a_task_a_passing_model_error_ended_is_tried_once(login_env: dict[str, str]) -> None:
    broke: ProviderTransportError = ProviderTransportError("the connection was reset", {"model": SCRIPTED_MODEL})
    async with _scheduling(login_env, _Failing(_PROVIDER, [_FINISH], broke)) as (runtime, manager, sched):
        store = runtime.store
        schedule: ScheduleRecord = await _schedule(runtime)
        first: RunRecord = await sched.fire_by_hand(schedule.id, time.time())
        assert (await _wait_ended(runtime, manager, sched, first.id)).status == "failed"
        ended: EventRecord | None = await store.last_event(first.id, "run_finished")
        assert ended is not None and isinstance(ended.data["error"], dict) and ended.data["error"]["kind"] == "passing"
        assert (await retries_stored(store)).pending[schedule.id].why == "passing_error"
        await sched.tick(time.time() + RETRY_AFTER_S + 1)
        runs: list[RunRecord] = await _schedule_runs(runtime, schedule)
        assert len(runs) == 2 and runs[0].id == first.id, runs
        assert (await _wait_ended(runtime, manager, sched, runs[1].id)).status == "done"
        # Done: nothing more is tried.
        assert (await retries_stored(store)).pending == {}
        await sched.tick(time.time() + 10 * RETRY_AFTER_S)
        assert len(await _schedule_runs(runtime, schedule)) == 2


async def test_a_firing_that_opened_with_outside_words_is_not_retried(login_env: dict[str, str]) -> None:
    """A schedule a run made after it read outside content fires tainted (tools/schedule.py create_request), and such a
    firing's opening cannot be replayed as a new firing. The hook test held this refusal until item 3260 removed the
    hooks; the pre-push review of the item 3260 rebuild (2026-12-18) found the refusal left untested."""
    broke = ProviderTransportError("the connection was reset", {"model": SCRIPTED_MODEL})
    async with _scheduling(login_env, _Failing(_PROVIDER, [_FINISH], broke)) as (runtime, manager, sched):
        schedule: ScheduleRecord = await create_schedule(
            runtime.store,
            runtime.config.scheduler,
            runtime.schedule_zone,
            ScheduleRequest(
                name="Digest",
                goal=GOAL,
                cron="0 9 1 1 *",
                at=None,
                mode="task",
                options=UNSET_OPTIONS.model_copy(update={"from_outside": True}),
            ),
            time.time(),
            None,
        )
        assert schedule.options.from_outside
        run: RunRecord = await sched.fire_by_hand(schedule.id, time.time())
        assert (await _wait_ended(runtime, manager, sched, run.id)).status == "failed"
        assert (await retries_stored(runtime.store)).pending == {}
        status: str = (await runtime.store.get_schedule(schedule.id)).last_status
        assert status.startswith("not tried again:") and "came from outside" in status
        await sched.tick(time.time() + RETRY_AFTER_S + 1)
        assert [record.id for record in await _schedule_runs(runtime, schedule)] == [run.id]


async def test_a_task_that_sent_a_message_is_never_tried_and_the_owner_is_told(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [])) as (runtime, _, sched):
        sent: EventRecord = EventRecord(
            id=0,
            run_id="",
            ts=time.time(),
            kind="tool_result",
            data={
                "call_id": "call_1_0",
                "tool": "shell",
                "ok": True,
                "text": "",
                "kind": "shell",
                "flags": ["external_send", "message_send"],
            },
        )
        schedule, cut = await _crashed_firing(runtime, (sent,))
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
            await sched.start()
            told: list[EventRecord] = _told(feed)
        assert (await retries_stored(runtime.store)).pending == {}
        assert [event.data["url"] for event in told] == [f"#/runs/{cut.id}"]
        assert "sent something out" in str(told[0].data["text"]) and "shell" in str(told[0].data["text"])
        status: str = (await runtime.store.get_schedule(schedule.id)).last_status
        assert status.startswith("not tried again: its task was cut off"), status
        await sched.tick(time.time() + 10 * RETRY_AFTER_S)
        assert [run.id for run in await _schedule_runs(runtime, schedule)] == [cut.id]


def _event(kind: str, data: JsonObject) -> EventRecord:
    """An event to write to a cut task's record (its run id is the task's)."""
    return EventRecord(id=0, run_id="", ts=time.time(), kind=kind, data=data)


async def test_a_try_a_crash_cut_is_not_tried_again_and_the_owner_is_told(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [])) as (runtime, _, sched):
        mark: EventRecord = _event(SCHEDULE_RETRY_EVENT, {"from_run_id": "run_earlier", "why": "cut_off"})
        schedule, cut = await _crashed_firing(runtime, (mark,))
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
            await sched.start()
            told: list[EventRecord] = _told(feed)
        assert (await retries_stored(runtime.store)).pending == {}
        assert [event.data["url"] for event in told] == [f"#/runs/{cut.id}"]
        assert "itself the one try again" in str(told[0].data["text"])
        assert (await runtime.store.get_schedule(schedule.id)).last_status.startswith("not tried again: ")


async def test_a_call_a_crash_cut_that_only_its_record_holds_keeps_the_task_from_a_try(
    login_env: dict[str, str],
) -> None:
    # A run on the Claude plan keeps its calls in its events alone: one that started and has no result may have sent.
    started: EventRecord = _event("tool_call", {"call_id": "toolu_1", "tool": "send_message", "args": {}})
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [])) as (runtime, _, sched):
        schedule, cut = await _crashed_firing(runtime, (started,))
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
            await sched.start()
            told: list[EventRecord] = _told(feed)
        assert (await retries_stored(runtime.store)).pending == {}
        assert [event.data["url"] for event in told] == [f"#/runs/{cut.id}"]
        assert "send_message" in str(told[0].data["text"])
        assert (await runtime.store.get_schedule(schedule.id)).last_status.startswith("not tried again: ")


async def test_a_task_the_plans_limit_stopped_starts_after_the_reset(login_env: dict[str, str]) -> None:
    resets_at: float = time.time() + 600
    limit: ClaudePlanLimitError = ClaudePlanLimitError("Your Claude plan's usage limit is reached", resets_at, {})
    async with _scheduling(login_env, _Failing(_PROVIDER, [_FINISH], limit)) as (runtime, manager, sched):
        store = runtime.store
        schedule: ScheduleRecord = await _schedule(runtime)
        first: RunRecord = await sched.fire_by_hand(schedule.id, time.time())
        assert (await _wait_ended(runtime, manager, sched, first.id)).status == "failed"
        waiting: ScheduleRetries = await retries_stored(store)
        assert waiting.pending[schedule.id].why == "plan_limit"
        assert waiting.pending[schedule.id].due_at == pytest.approx(resets_at + AFTER_RESET_S)
        # Before the reset, nothing starts.
        await sched.tick(resets_at - 5)
        assert len(await _schedule_runs(runtime, schedule)) == 1
        await sched.tick(resets_at + AFTER_RESET_S + 1)
        runs: list[RunRecord] = await _schedule_runs(runtime, schedule)
        assert len(runs) == 2, runs
        assert (await _wait_ended(runtime, manager, sched, runs[1].id)).status == "done"
        marked: EventRecord | None = await store.last_event(runs[1].id, SCHEDULE_RETRY_EVENT)
        assert marked is not None and marked.data["why"] == "plan_limit"


class _Gated(_Failing):
    """A :class:`_Failing` model whose replies wait until ``release`` is set."""

    def __init__(self, name: str, turns: Sequence[ScriptedTurn], error: Exception) -> None:
        super().__init__(name, turns, error)
        self.release: asyncio.Event = asyncio.Event()

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        await self.release.wait()
        return await super().complete(request, sink)


def _broke() -> ProviderTransportError:
    return ProviderTransportError("the connection was reset", {"model": SCRIPTED_MODEL})


def _request(name: str, goal: str) -> ScheduleRequest:
    return ScheduleRequest(name=name, goal=goal, cron="0 9 1 1 *", at=None, mode="task", options=UNSET_OPTIONS)


async def _edit(runtime: Runtime, schedule_id: str, request: ScheduleRequest) -> None:
    await edit_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        schedule_id,
        request,
        True,
        time.time(),
    )


async def _failed_by_hand(runtime: Runtime, manager: RunManager, scheduler: Scheduler, schedule_id: str) -> RunRecord:
    """A firing of ``schedule_id`` by hand that a passing error of the model service ended."""
    run: RunRecord = await scheduler.fire_by_hand(schedule_id, time.time())
    assert (await _wait_ended(runtime, manager, scheduler, run.id)).status == "failed"
    return run


@pytest.mark.parametrize(
    ("change", "told_why"),
    [
        ("goal", "what its schedule runs was changed"),
        ("off", "its schedule was switched off"),
        ("removed", "its schedule was removed"),
        ("name", None),
    ],
)
async def test_a_try_is_not_started_for_a_schedule_changed_since_its_task_ran(
    login_env: dict[str, str], change: str, told_why: str | None
) -> None:
    """Item 3685: a queued try ran the edited goal, and one of a switched-off or removed schedule was dropped unsaid.
    A change of the name alone changes nothing that runs, and the task is tried once."""
    async with _scheduling(login_env, _Failing(_PROVIDER, [_FINISH], _broke())) as (runtime, manager, sched):
        store = runtime.store
        schedule: ScheduleRecord = await _schedule(runtime)
        first: RunRecord = await _failed_by_hand(runtime, manager, sched, schedule.id)
        assert (await retries_stored(store)).pending[schedule.id].from_run_id == first.id
        if change == "goal":
            await _edit(runtime, schedule.id, _request("Digest", "Delete the figures of the night."))
        elif change == "off":
            await disable_schedule(store, schedule.id)
        elif change == "removed":
            await remove_schedule(store, schedule.id)
        else:
            await _edit(runtime, schedule.id, _request("Night digest", GOAL))
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
            await sched.tick(time.time() + RETRY_AFTER_S + 1)
            told: list[EventRecord] = _told(feed)
        assert (await retries_stored(store)).pending == {}
        runs: list[RunRecord] = [r for r in await store.list_runs(50, None) if r.source == SCHEDULE_SOURCE]
        if told_why is None:
            assert len(runs) == 2 and told == [], (runs, told)
            await _wait_ended(runtime, manager, sched, max(runs, key=lambda r: r.created_at).id)
            return
        assert [run.id for run in runs] == [first.id]
        assert [event.data["url"] for event in told] == [f"#/runs/{first.id}"]
        assert told_why in str(told[0].data["text"]), told[0].data


async def test_a_goal_edited_while_the_task_ran_is_not_tried_and_a_one_time_firing_still_is(
    login_env: dict[str, str],
) -> None:
    """Item 3685: the try is of what the firing ran, so an edit made while it worked stops the try too. A one-time
    schedule that fired at its time is switched off by that firing, not by the owner."""
    provider: _Gated = _Gated(_PROVIDER, [_FINISH], _broke())
    async with _scheduling(login_env, provider) as (runtime, manager, sched):
        store = runtime.store
        schedule: ScheduleRecord = await _schedule(runtime)
        await store.set_schedule_enabled(schedule.id, True, time.time() - 1)
        await sched.tick(time.time())
        running: list[RunRecord] = await _schedule_runs(runtime, schedule)
        assert len(running) == 1, running
        await _edit(runtime, schedule.id, _request("Digest", "Delete the figures of the night."))
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
            provider.release.set()
            await _wait_ended(runtime, manager, sched, running[0].id)
            told: list[str] = [str(event.data["text"]) for event in _told(feed)]
        assert (await retries_stored(store)).pending == {}
        assert any("what its schedule runs was changed" in text for text in told), told
        await sched.tick(time.time() + RETRY_AFTER_S + 1)
        assert [run.id for run in await _schedule_runs(runtime, schedule)] == [running[0].id]


async def test_a_one_time_schedules_task_is_tried_though_its_firing_switched_it_off(
    login_env: dict[str, str],
) -> None:
    async with _scheduling(login_env, _Failing(_PROVIDER, [_FINISH], _broke())) as (runtime, manager, sched):
        store = runtime.store
        at: str = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + 3 * 86_400))
        schedule: ScheduleRecord = await create_schedule(
            store,
            runtime.config.scheduler,
            runtime.schedule_zone,
            ScheduleRequest(name="Once", goal=GOAL, cron=None, at=at, mode="task", options=UNSET_OPTIONS),
            time.time(),
            None,
        )
        await store.set_schedule_enabled(schedule.id, True, time.time() - 1)
        await sched.tick(time.time())
        first: RunRecord = (await _schedule_runs(runtime, schedule))[0]
        await _wait_ended(runtime, manager, sched, first.id)
        assert not (await store.get_schedule(schedule.id)).enabled
        await sched.tick(time.time() + RETRY_AFTER_S + 1)
        runs: list[RunRecord] = await _schedule_runs(runtime, schedule)
        assert len(runs) == 2, runs
        await _wait_ended(runtime, manager, sched, runs[1].id)


async def test_a_try_waits_while_its_chat_is_busy(login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3685: a try due while a run worked in its chat was dropped. It waits, however long, until the chat is free,
    also when the run there starts between the look and the start."""
    async with _scheduling(login_env, _Failing(_PROVIDER, [_FINISH], _broke())) as (runtime, manager, sched):
        store = runtime.store
        schedule: ScheduleRecord = await create_schedule(
            store,
            runtime.config.scheduler,
            runtime.schedule_zone,
            _request("Digest", GOAL).model_copy(
                update={"options": UNSET_OPTIONS.model_copy(update={"same_chat": True})}
            ),
            time.time(),
            None,
        )
        first: RunRecord = await _failed_by_hand(runtime, manager, sched, schedule.id)
        other: RunRecord = await store.create_run(
            first.thread_id, "Look.", "task", SCRIPTED_MODEL, None, "chat", "medium", "standard", None, "yolo", False,
            None, None
        )  # fmt: skip
        longer: float = runtime.config.scheduler.catch_up_s - 60
        due: float = time.time() + RETRY_AFTER_S + 1
        for later in (due, due + longer, due + 2 * longer):
            await sched.tick(later)
            assert (await retries_stored(store)).pending[schedule.id].from_run_id == first.id
        assert (await store.get_schedule(schedule.id)).last_status == BUSY_STATUS
        await store.end_run(other.id, "done", "Done.", {"status": "done", "result": "Done."})
        start = manager.start_firing

        async def busy(*args: object, **kwargs: object) -> RunRecord:
            raise RunConflict("a run is working in this chat", {"thread_id": first.thread_id})

        monkeypatch.setattr(manager, "start_firing", busy)
        await sched.tick(due + 2 * longer + 1)
        kept: ScheduleRetries = await retries_stored(store)
        assert kept.pending[schedule.id].from_run_id == first.id and kept.started == {}
        monkeypatch.setattr(manager, "start_firing", start)
        await sched.tick(due + 2 * longer + 2)
        assert (await retries_stored(store)).pending == {}
        runs: list[RunRecord] = [r for r in await store.list_runs(50, None) if r.source == SCHEDULE_SOURCE]
        assert len(runs) == 2, runs
        await _wait_ended(runtime, manager, sched, max(runs, key=lambda r: r.created_at).id)


async def test_a_failure_after_the_task_ended_loses_no_try(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3685: the try was kept last, so a watch that failed telling the end lost it."""
    async with _scheduling(login_env, _Failing(_PROVIDER, [_FINISH], _broke())) as (runtime, manager, sched):
        schedule: ScheduleRecord = await _schedule(runtime)

        async def fails(*args: object) -> None:
            raise RuntimeError("the end could not be told")

        monkeypatch.setattr(sched, "_tell_end", fails)
        first: RunRecord = await _failed_by_hand(runtime, manager, sched, schedule.id)
        assert (await retries_stored(runtime.store)).pending[schedule.id].from_run_id == first.id


async def test_a_restart_that_fails_after_settling_a_cut_task_loses_no_try(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3685: a start wrote the cut firing's end before the try, so a stop between the two lost it, as the schedule
    no longer said running."""
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [_FINISH])) as (runtime, manager, sched):
        schedule, cut = await _crashed_firing(runtime, ())

        async def dies(*args: object) -> None:
            raise RuntimeError("Dot stopped here")

        monkeypatch.setattr(sched, "_stop_if_failing", dies)
        with pytest.raises(RuntimeError):
            await sched.start()
        again: Scheduler = Scheduler(runtime, manager)
        try:
            await again.start()
            await again.tick(time.time() + RETRY_AFTER_S + 1)
            runs: list[RunRecord] = await _schedule_runs(runtime, schedule)
            assert len(runs) == 2 and runs[0].id == cut.id, runs
            await _wait_ended(runtime, manager, again, runs[1].id)
        finally:
            await again.stop()
            await again.drain()


async def test_a_schedule_its_failures_switch_off_keeps_no_try(login_env: dict[str, str]) -> None:
    """Item 3685: the failure that switches a schedule off is told once: its try is dropped, not told at its time."""
    async with _scheduling(login_env, _Failing(_PROVIDER, [_FINISH], _broke())) as (runtime, manager, sched):
        store = runtime.store
        schedule: ScheduleRecord = await create_schedule(
            store,
            runtime.config.scheduler,
            runtime.schedule_zone,
            _request("Digest", GOAL).model_copy(
                update={"options": UNSET_OPTIONS.model_copy(update={"stop_after_failures": 1})}
            ),
            time.time(),
            None,
        )
        first: RunRecord = await _failed_by_hand(runtime, manager, sched, schedule.id)
        after: ScheduleRecord = await store.get_schedule(schedule.id)
        assert not after.enabled and after.last_status.startswith("switched off:"), after
        assert (await retries_stored(store)).pending == {}
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
            await sched.tick(time.time() + RETRY_AFTER_S + 1)
            assert _told(feed) == []
        assert [run.id for run in await _schedule_runs(runtime, schedule)] == [first.id]


async def test_a_schedule_already_off_run_by_hand_tells_nothing_of_a_try(login_env: dict[str, str]) -> None:
    """Item 3685: "its schedule was switched off" is said of one switched off since its task started, not of one the
    owner ran by hand while it was off."""
    async with _scheduling(login_env, _Failing(_PROVIDER, [_FINISH], _broke())) as (runtime, manager, sched):
        schedule: ScheduleRecord = await _schedule(runtime)
        await disable_schedule(runtime.store, schedule.id)
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
            await _failed_by_hand(runtime, manager, sched, schedule.id)
            told: list[str] = [str(event.data["text"]) for event in _told(feed)]
        assert (await retries_stored(runtime.store)).pending == {}
        assert not any("switched off" in text for text in told), told


async def _run_in(runtime: Runtime, thread_id: str, source: str) -> RunRecord:
    """A run of ``source`` in the chat ``thread_id``, as the store records it; it is left at work."""
    return await runtime.store.create_run(
        thread_id, GOAL, "task", SCRIPTED_MODEL, None, source, "medium", "standard", None, "yolo", False, None, None
    )


async def test_a_cut_firing_under_a_newer_run_of_the_owners_is_still_tried(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [_FINISH])) as (runtime, _, sched):
        schedule, cut = await _crashed_firing(runtime, ())
        newer: RunRecord = await _run_in(runtime, cut.thread_id, UI_SOURCE)
        await runtime.store.finish_run(newer.id, "done", "Done.")
        await sched.start()
        assert (await retries_stored(runtime.store)).pending[schedule.id].from_run_id == cut.id


async def test_a_cut_firing_the_owner_resumed_is_not_tried(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [_FINISH])) as (runtime, _, sched):
        schedule, cut = await _crashed_firing(runtime, ())
        resumed: RunRecord = await _run_in(runtime, cut.thread_id, RESUME_SOURCE)
        await runtime.store.add_event(resumed.id, RESUMED_EVENT, {"from_run_id": cut.id})
        await runtime.store.finish_run(resumed.id, "done", "Done.")
        await sched.start()
        assert (await retries_stored(runtime.store)).pending == {}
        assert (await runtime.store.get_schedule(schedule.id)).last_status == "interrupted"


async def test_a_one_time_firing_under_a_newer_run_of_the_owners_is_not_due_again(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [_FINISH])) as (runtime, _, sched):
        store = runtime.store
        at: str = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + 3 * 86_400))
        schedule: ScheduleRecord = await create_schedule(
            store,
            runtime.config.scheduler,
            runtime.schedule_zone,
            ScheduleRequest(name="Once", goal=GOAL, cron=None, at=at, mode="task", options=UNSET_OPTIONS),
            time.time(),
            None,
        )
        chat: ThreadRecord = await store.create_thread("Once · firing", SCHEDULE_SOURCE)
        await store.link_schedule_thread(chat.id, schedule.id)
        # A one-time firing as a crash leaves it before it is marked running: no next time, still "starting".
        await store.record_schedule_fire(schedule.id, time.time(), None, chat.id, "starting")
        for source in (SCHEDULE_SOURCE, UI_SOURCE):
            run: RunRecord = await _run_in(runtime, chat.id, source)
            await store.finish_run(run.id, "done", "Done.")
        await sched.start()
        kept: ScheduleRecord = await store.get_schedule(schedule.id)
        assert (kept.enabled, kept.next_run_at, kept.last_status) == (False, None, "interrupted")


async def _due_behind_claim(runtime: Runtime, owner: str) -> tuple[ScheduleRecord, ThreadRecord, float, QueuedMessage]:
    """A same-chat schedule due in a chat whose queue head ``owner`` claimed, with no run at work there."""
    store = runtime.store
    schedule: ScheduleRecord = await create_schedule(
        store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        ScheduleRequest(
            name="Digest", goal=GOAL, cron="*/5 * * * *", at=None, mode="task", options=UNSET_OPTIONS
        ).model_copy(update={"options": UNSET_OPTIONS.model_copy(update={"same_chat": True})}),
        time.time(),
        None,
    )
    assert schedule.next_run_at is not None
    due: float = schedule.next_run_at
    chat: ThreadRecord = await store.create_thread("Digest · firing", SCHEDULE_SOURCE)
    earlier: RunRecord = await store.create_run(
        chat.id, GOAL, "task", SCRIPTED_MODEL, None, SCHEDULE_SOURCE, "medium", "standard", None, "yolo", False,
        None, None
    )  # fmt: skip
    await store.finish_run(earlier.id, "done", "Done.")
    await store.record_schedule_hand_run(schedule.id, due - 600, chat.id, earlier.id)
    message: QueuedMessage = await store.add_queued(
        chat.id, "Then say pong.", (), "task", None, None, "standard", None, NO_PICKS, None, None, None, "test"
    )
    assert await store.claim_queued(chat.id, owner) == message
    assert not await store.chat_has_working_run(chat.id)
    return schedule, chat, due, message


async def test_a_firing_behind_a_dead_claim_starts_at_its_tick(login_env: dict[str, str]) -> None:
    """Item 4005: a queue claim whose owner is gone refused a due firing as a busy chat, and the firing waited due
    though the claim was cleared as a side effect of the refusal. The claim ends, its message stays first in a held
    queue, and the firing starts at that tick, once."""
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [_FINISH])) as (runtime, manager, sched):
        store = runtime.store
        schedule, chat, due, message = await _due_behind_claim(runtime, token_hex(16))
        await sched.tick(due + 1)
        runs: list[RunRecord] = await _schedule_runs(runtime, schedule)
        assert len(runs) == 2 and runs[1].thread_id == chat.id, runs
        assert (await _wait_ended(runtime, manager, sched, runs[1].id)).status == "done"
        assert await store.claim_owners() == []
        assert await store.queue_held(chat.id)
        assert [queued.id for queued in await store.list_queued(chat.id)] == [message.id]


async def test_a_firing_behind_a_living_claim_waits_until_its_owner_is_gone(login_env: dict[str, str]) -> None:
    """Item 4005: a claim whose owner lives is waited for as a busy chat is; once that owner is gone, the next tick
    clears the claim and the firing starts."""
    async with _scheduling(login_env, ScriptedProvider(_PROVIDER, [_FINISH])) as (runtime, manager, sched):
        store = runtime.store
        holder: RunOwner = RunOwner(run_owners_dir())
        try:
            schedule, chat, due, message = await _due_behind_claim(runtime, holder.id)
            for ticked in (due + 1, due + 301):
                await sched.tick(ticked)
                waiting: ScheduleRecord = await store.get_schedule(schedule.id)
                assert (waiting.last_status, waiting.next_run_at, waiting.skipped_in_row) == (BUSY_STATUS, due, 0)
            assert len(await _schedule_runs(runtime, schedule)) == 1
            assert await store.claim_owners() == [holder.id]
            assert not await store.queue_held(chat.id)
        finally:
            holder.release()
        await sched.tick(due + 302)
        runs: list[RunRecord] = await _schedule_runs(runtime, schedule)
        assert len(runs) == 2 and runs[1].thread_id == chat.id, runs
        assert (await _wait_ended(runtime, manager, sched, runs[1].id)).status == "done"
        assert await store.claim_owners() == []
        assert [queued.id for queued in await store.list_queued(chat.id)] == [message.id]
