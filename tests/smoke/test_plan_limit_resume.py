"""A run the owner started that the Claude plan's limit ended goes on by itself after the reset (item 4066), in the
real store and manager with a scripted model and a clock the test moves: once, not when cancelled, not after a
message that starts a run or a Stop (a message that only waits in the held queue goes on after it), after a
restart and after the Mac slept through the reset, in two chats at once, again when the
run that went on did a tool step (at most five times in a row) and not when it did none."""

import asyncio
import contextlib
import sqlite3
import time
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager

import httpx
import pytest

from dotagent.agent import manager as manager_module
from dotagent.agent.helper_reports import DetachedHelper
from dotagent.agent.manager import RunManager
from dotagent.agent.resume import InterruptedCall
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ClaudePlanLimitError, RunConflict
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.policy.types import ApprovalMode
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.server import UI_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, EventRecord, RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio

TOKEN: str = "test-token-4066"
GOAL: str = "Collect the figures of the night."
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 60.0
# The margin after the reset at which the run goes on again.
_AFTER_RESET_S: float = 60.0
_RETRY_S: float = 300.0
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)
)
_STEP: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="shell", arguments={"command": "true", "timeout_s": 13}),)
)


def _limit(resets_at: float | None) -> ClaudePlanLimitError:
    return ClaudePlanLimitError("Your Claude plan's usage limit is reached", resets_at, {})


class _Script(ScriptedProvider):
    """A scripted model whose replies are turns or errors, in order; ``gate`` holds the first reply until set."""

    def __init__(self, outcomes: Sequence[ScriptedTurn | Exception]) -> None:
        super().__init__(_PROVIDER, [])
        self._outcomes: list[ScriptedTurn | Exception] = list(outcomes)
        self.gate: asyncio.Event | None = None

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if self.gate is not None:
            gate, self.gate = self.gate, None
            await gate.wait()
        outcome: ScriptedTurn | Exception = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        self._turns, self._served = (outcome,), 0
        return await super().complete(request, sink)


@asynccontextmanager
async def _daemon(
    script: _Script,
) -> AsyncIterator[tuple[Runtime, RunManager, httpx.AsyncClient]]:
    config: AppConfig = eval_config(load_default_config())
    config = config.model_copy(update={"agent": config.agent.model_copy(update={"model_wait_s": 0.0})})
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        manager: RunManager = RunManager(runtime)
        await runtime.router.register(_PROVIDER, script)
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=8765,
            started_at=time.time(),
            stopping=asyncio.Event(),
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(context)),
                base_url="http://127.0.0.1:8765",
                headers={"Authorization": f"Bearer {TOKEN}"},
            ) as client:
                yield runtime, manager, client
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


async def _start(manager: RunManager, thread_id: str | None = None, source: str = UI_SOURCE) -> RunRecord:
    return await manager.start(
        GOAL, "task", SCRIPTED_MODEL, thread_id, source, None, None, "standard", None, "yolo", False, ()
    )


async def _ended(manager: RunManager, run_id: str) -> RunRecord:
    """The run ended, and its tail (which arms the auto-resume) over too."""
    async with asyncio.timeout(_WAIT_S):
        ended: RunRecord = await manager.wait(run_id)
        drive: asyncio.Task[None] | None = manager._drives.get(run_id)
        if drive is not None:
            await drive
    return ended


async def _runs(runtime: Runtime, thread_id: str) -> list[RunRecord]:
    runs: list[RunRecord] = await runtime.store.list_runs(50, thread_id)
    return sorted(runs, key=lambda run: run.created_at)


async def _limited(manager: RunManager, resets_at: float, thread_id: str | None = None) -> RunRecord:
    """A run of the owner's that the plan's limit ended, with its auto-resume armed for ``resets_at`` + the margin."""
    run: RunRecord = await _start(manager, thread_id)
    ended: RunRecord = await _ended(manager, run.id)
    assert ended.status == "failed", ended
    assert await manager.auto_resume_at(run.id) == resets_at + _AFTER_RESET_S
    return ended


async def test_a_limited_run_goes_on_once_after_the_reset_and_its_queue_with_it() -> None:
    resets_at: float = time.time() + 3600
    script: _Script = _Script([_limit(resets_at), _FINISH, _FINISH])
    script.gate = asyncio.Event()
    async with _daemon(script) as (runtime, manager, _client):
        run: RunRecord = await _start(manager)
        await manager.queue(
            run.thread_id, "Then the morning figures.", (), "task", SCRIPTED_MODEL, None, "standard", None,
            NO_PICKS, "yolo", False, None, UI_SOURCE,
        )  # fmt: skip
        assert script.gate is not None
        script.gate.set()
        ended: RunRecord = await _ended(manager, run.id)
        assert ended.status == "failed" and await runtime.store.queue_held(run.thread_id)
        assert await manager.auto_resume_at(run.id) == resets_at + _AFTER_RESET_S
        # Not before its time.
        await manager.resume_due(resets_at + _AFTER_RESET_S - 1)
        assert [one.id for one in await _runs(runtime, run.thread_id)] == [run.id]
        await manager.resume_due(resets_at + _AFTER_RESET_S)
        runs: list[RunRecord] = await _runs(runtime, run.thread_id)
        assert len(runs) == 2, runs
        resumed: RunRecord = await _ended(manager, runs[1].id)
        assert (resumed.status, resumed.approvals) == ("done", "yolo"), resumed
        marked: EventRecord | None = await runtime.store.last_event(resumed.id, "resumed")
        assert marked is not None and marked.data["automatic"] is True and marked.data["from_run_id"] == run.id
        # The queue the limit held went on after it, and nothing starts a second time.
        queued: list[RunRecord] = await _runs(runtime, run.thread_id)
        assert len(queued) == 3 and (await _ended(manager, queued[2].id)).status == "done"
        await manager.resume_due(resets_at + 10 * _AFTER_RESET_S)
        assert len(await _runs(runtime, run.thread_id)) == 3


async def test_the_owner_can_cancel_the_auto_resume_and_the_run_view_says_when_it_was() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, client):
        run: RunRecord = await _limited(manager, resets_at)
        detail: httpx.Response = await client.get(f"/api/runs/{run.id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["auto_resume_at"] == resets_at + _AFTER_RESET_S
        # The phone reads the chat again when its revision moves: its card says when the task goes on.
        armed: int = await runtime.store.thread_revision(run.thread_id)
        # The phone's button, with the phone's own key: not the Mac's token.
        code: str = (await client.post("/api/phone/pairing")).json()["code"]
        paired: httpx.Response = await client.post("/api/phone/pair", json={"code": code})
        assert paired.status_code == 200, paired.text
        cancelled: httpx.Response = await client.post(
            f"/api/runs/{run.id}/auto-resume/cancel", headers={"Authorization": f"Bearer {paired.json()['token']}"}
        )
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["auto_resume_at"] is None
        assert await runtime.store.thread_revision(run.thread_id) > armed
        await manager.resume_due(resets_at + _AFTER_RESET_S + 1)
        assert [one.id for one in await _runs(runtime, run.thread_id)] == [run.id]


async def test_a_message_that_only_waits_in_the_held_queue_does_not_drop_the_auto_resume() -> None:
    """A message that only waits is no "I take it back": it goes on after the run that resumed, like the others."""
    resets_at: float = time.time() + 3600
    script: _Script = _Script([_limit(resets_at), _FINISH, _FINISH, _FINISH])
    script.gate = asyncio.Event()
    async with _daemon(script) as (runtime, manager, _client):
        run: RunRecord = await _start(manager)
        await manager.queue(
            run.thread_id, "Then the morning figures.", (), "task", SCRIPTED_MODEL, None, "standard", None,
            NO_PICKS, "yolo", False, None, UI_SOURCE,
        )  # fmt: skip
        assert script.gate is not None
        script.gate.set()
        await _ended(manager, run.id)
        assert await manager.auto_resume_at(run.id) is not None
        # The owner writes again while the queue is held: the message waits, the auto-resume stays.
        await manager.queue(
            run.thread_id, "And the evening ones too.", (), "task", SCRIPTED_MODEL, None, "standard", None,
            NO_PICKS, "yolo", False, None, UI_SOURCE,
        )  # fmt: skip
        assert await manager.auto_resume_at(run.id) == resets_at + _AFTER_RESET_S
        await manager.resume_due(resets_at + _AFTER_RESET_S)
        # The resumed run first, then the waiting messages one after the other.
        runs: list[RunRecord] = await _runs(runtime, run.thread_id)
        async with asyncio.timeout(_WAIT_S):
            while len(runs) < 4:
                assert (await _ended(manager, runs[-1].id)).status == "done"
                runs = await _runs(runtime, run.thread_id)
        assert (await _ended(manager, runs[-1].id)).status == "done"
        assert [one.goal for one in runs[2:]] == ["Then the morning figures.", "And the evening ones too."]


async def test_a_message_that_starts_a_run_drops_the_auto_resume() -> None:
    """Nothing was queued when the limit ended, so no hold: the owner's next message starts at once, and the
    run that would have gone on by itself no longer does."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        await manager.queue(
            run.thread_id, "Forget that, do this instead.", (), "task", SCRIPTED_MODEL, None, "standard", None,
            NO_PICKS, "yolo", False, None, UI_SOURCE,
        )  # fmt: skip
        runs: list[RunRecord] = await _runs(runtime, run.thread_id)
        assert len(runs) == 2 and runs[1].goal == "Forget that, do this instead.", runs
        assert (await _ended(manager, runs[1].id)).status == "done"
        assert await manager.auto_resume_at(run.id) is None
        await manager.resume_due(resets_at + _AFTER_RESET_S + 1)
        assert len(await _runs(runtime, run.thread_id)) == 2


async def test_a_restart_refusal_keeps_the_entry_for_the_next_daemon() -> None:
    """A drain under way (the restart fence refusing new runs) must not lose the entry: it is put back
    unclaimed, this tick does not claim it again, and the next daemon fires it once."""
    from dotagent.restart_flag import FENCE_KEY

    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        # The fence as `service restart --when-idle` leaves it while it drains.
        await runtime.store.kv_set(FENCE_KEY, repr(time.time() + 180.0))
        async with asyncio.timeout(_WAIT_S):
            assert await manager.resume_due(resets_at + _AFTER_RESET_S) == 0
        assert [one.id for one in await _runs(runtime, run.thread_id)] == [run.id]
        assert await manager.auto_resume_at(run.id) == resets_at + _AFTER_RESET_S
        # The next daemon, the fence lifted: it goes on, once, and the count is still the first of the row.
        await runtime.store.clear_restart_fence()
        restarted: RunManager = RunManager(runtime)
        try:
            assert await restarted.resume_due(resets_at + _AFTER_RESET_S) == 1
            runs: list[RunRecord] = await _runs(runtime, run.thread_id)
            assert len(runs) == 2 and (await _ended(restarted, runs[1].id)).status == "done"
            marked: EventRecord | None = await runtime.store.last_event(run.id, "plan_limit_auto_resume")
            assert marked is not None and marked.data["count"] == 1
            assert await restarted.resume_due(resets_at + _AFTER_RESET_S + 1) == 0
            assert len(await _runs(runtime, run.thread_id)) == 2
        finally:
            await restarted.shutdown()


async def test_a_cancel_while_claimed_is_not_resurrected_by_a_restart_refusal() -> None:
    from dotagent.core.errors import RestartingError

    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        real_resume = manager._resume

        async def cancelling_resume(old: RunRecord, calls: object, automatic: bool) -> RunRecord:
            await manager.cancel_auto_resume(old.id)
            raise RestartingError("Dot is restarting: send this again in a moment", {"thread_id": old.thread_id})

        manager._resume = cancelling_resume  # type: ignore[method-assign]
        try:
            assert await manager.resume_due(resets_at + _AFTER_RESET_S) == 0
        finally:
            manager._resume = real_resume  # type: ignore[method-assign]
        assert await manager.auto_resume_at(run.id) is None
        await manager.resume_due(resets_at + _AFTER_RESET_S + 1)
        assert [one.id for one in await _runs(runtime, run.thread_id)] == [run.id]


@pytest.mark.parametrize("stop", ["chat", "emergency", "by_hand"])
async def test_a_stop_or_a_resume_by_hand_drops_the_auto_resume(stop: str) -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        if stop == "chat":
            assert await manager.stop_chat(run.thread_id) == []
        elif stop == "emergency":
            assert await manager.emergency_stop() == []
        else:
            resumed: RunRecord = await manager.resume(run.id)
            assert (await _ended(manager, resumed.id)).status == "done"
        await manager.resume_due(resets_at + _AFTER_RESET_S + 1)
        runs: list[RunRecord] = await _runs(runtime, run.thread_id)
        assert len(runs) == (2 if stop == "by_hand" else 1), runs
        assert await manager.auto_resume_at(run.id) is None


async def test_a_restart_and_a_sleep_through_the_reset_still_go_on_once() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        # Dot starts again (a new manager over the same store) long after the reset: the Mac slept through it.
        restarted: RunManager = RunManager(runtime)
        try:
            await restarted.resume_due(resets_at + 86_400)
            runs: list[RunRecord] = await _runs(runtime, run.thread_id)
            assert len(runs) == 2, runs
            assert (await _ended(restarted, runs[1].id)).status == "done"
            await restarted.resume_due(resets_at + 2 * 86_400)
            assert len(await _runs(runtime, run.thread_id)) == 2
        finally:
            await restarted.shutdown()


async def test_two_chats_go_on_at_their_own_resets() -> None:
    first_reset: float = time.time() + 3600
    second_reset: float = first_reset + 3600
    script: _Script = _Script([_limit(first_reset), _limit(second_reset), _FINISH, _FINISH])
    async with _daemon(script) as (runtime, manager, _client):
        first: RunRecord = await _limited(manager, first_reset)
        second: RunRecord = await _limited(manager, second_reset)
        await manager.resume_due(first_reset + _AFTER_RESET_S)
        assert len(await _runs(runtime, first.thread_id)) == 2
        assert len(await _runs(runtime, second.thread_id)) == 1
        await manager.resume_due(second_reset + _AFTER_RESET_S)
        for thread_id in (first.thread_id, second.thread_id):
            runs: list[RunRecord] = await _runs(runtime, thread_id)
            assert len(runs) == 2 and (await _ended(manager, runs[1].id)).status == "done"


async def test_a_run_that_went_on_and_did_a_step_arms_again() -> None:
    first_reset: float = time.time() + 3600
    second_reset: float = first_reset + 3600
    script: _Script = _Script([_limit(first_reset), _STEP, _limit(second_reset), _FINISH])
    async with _daemon(script) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, first_reset)
        await manager.resume_due(first_reset + _AFTER_RESET_S)
        went_on: RunRecord = (await _runs(runtime, run.thread_id))[1]
        assert (await _ended(manager, went_on.id)).status == "failed"
        assert await manager.auto_resume_at(went_on.id) == second_reset + _AFTER_RESET_S
        await manager.resume_due(second_reset + _AFTER_RESET_S)
        runs: list[RunRecord] = await _runs(runtime, run.thread_id)
        assert len(runs) == 3 and (await _ended(manager, runs[2].id)).status == "done"


async def test_a_run_that_went_on_and_did_no_step_waits_for_the_owner() -> None:
    first_reset: float = time.time() + 3600
    second_reset: float = first_reset + 3600
    script: _Script = _Script([_limit(first_reset), _limit(second_reset), _FINISH])
    async with _daemon(script) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, first_reset)
        await manager.resume_due(first_reset + _AFTER_RESET_S)
        went_on: RunRecord = (await _runs(runtime, run.thread_id))[1]
        assert (await _ended(manager, went_on.id)).status == "failed"
        assert await manager.auto_resume_at(went_on.id) is None
        await manager.resume_due(second_reset + _AFTER_RESET_S + 1)
        assert len(await _runs(runtime, run.thread_id)) == 2


async def test_at_most_five_auto_resumes_in_a_row() -> None:
    base: float = time.time() + 3600
    outcomes: list[ScriptedTurn | Exception] = [_limit(base)]
    for row in range(1, 7):
        outcomes += [_STEP, _limit(base + row * 3600)]
    outcomes.append(_FINISH)
    async with _daemon(_Script(outcomes)) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, base)
        for row in range(5):
            await manager.resume_due(base + row * 3600 + _AFTER_RESET_S)
            went_on: RunRecord = (await _runs(runtime, run.thread_id))[-1]
            assert (await _ended(manager, went_on.id)).status == "failed"
            if row < 4:
                assert await manager.auto_resume_at(went_on.id) == base + (row + 1) * 3600 + _AFTER_RESET_S
        # The fifth run that went on by itself did a step and met the limit again: it waits for the owner.
        fifth: RunRecord = (await _runs(runtime, run.thread_id))[-1]
        assert await manager.auto_resume_at(fifth.id) is None
        await manager.resume_due(base + 6 * 3600 + _AFTER_RESET_S)
        assert len(await _runs(runtime, run.thread_id)) == 6


async def test_no_auto_resume_without_a_reset_or_for_a_run_the_owner_did_not_start() -> None:
    resets_at: float = time.time() + 3600
    script: _Script = _Script([_limit(None), _limit(resets_at)])
    async with _daemon(script) as (_runtime, manager, _client):
        unknown: RunRecord = await _ended(manager, (await _start(manager)).id)
        assert await manager.auto_resume_at(unknown.id) is None
        scheduled: RunRecord = await _ended(manager, (await _start(manager, source="schedule")).id)
        assert await manager.auto_resume_at(scheduled.id) is None


async def test_a_task_moved_to_another_model_never_arms() -> None:
    """Item 4048: the owner moved the task to a model they picked; that run meeting the limit waits for them."""
    resets_at: float = time.time() + 3600
    script: _Script = _Script([_limit(resets_at), _limit(resets_at + 3600)])
    async with _daemon(script) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        moved: RunRecord = await manager.resume_on(run.id, SCRIPTED_MODEL)
        assert (await _ended(manager, moved.id)).status == "failed"
        assert await manager.auto_resume_at(run.id) is None
        assert await manager.auto_resume_at(moved.id) is None
        await manager.resume_due(resets_at + 3600 + _AFTER_RESET_S + 1)
        assert len(await _runs(runtime, run.thread_id)) == 2


async def test_an_entry_whose_chat_was_deleted_is_dropped_not_an_error() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        await runtime.store.delete_threads([run.thread_id])
        await manager.resume_due(resets_at + _AFTER_RESET_S + 1)
        assert await manager.auto_resume_at(run.id) is None


async def test_resume_off_neither_arms_nor_fires() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _limit(resets_at), _FINISH])) as (runtime, manager, _client):
        manager.set_resume_mode("off")
        off: RunRecord = await _ended(manager, (await _start(manager)).id)
        assert await manager.auto_resume_at(off.id) is None
        manager.set_resume_mode("safe")
        run: RunRecord = await _limited(manager, resets_at)
        manager.set_resume_mode("off")
        assert await manager.auto_resume_at(run.id) is None
        revision: int = await runtime.store.thread_revision(run.thread_id)
        await manager.resume_due(resets_at + _AFTER_RESET_S + 1)
        assert len(await _runs(runtime, run.thread_id)) == 1
        assert await runtime.store.thread_revision(run.thread_id) > revision
        assert await manager.auto_resume_at(run.id) is None


async def test_an_entry_armed_by_another_process_is_seen_and_a_cancel_drops_it_for_good() -> None:
    from dotagent.agent.plan_limit_resumes import PlanLimitResume, put

    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _ended(manager, (await _start(manager)).id)
        await manager.cancel_auto_resume(run.id)
        # Another process arms this one after the daemon's own was cancelled.
        assert await manager.auto_resume_at(run.id) is None
        other: Store = await Store.open(runtime.store._database, runtime.store._image_dir)
        try:
            await put(
                other,
                PlanLimitResume(run_id=run.id, thread_id=run.thread_id, due_at=resets_at + _AFTER_RESET_S, count=0),
            )
        finally:
            await other.close()
        assert await manager.auto_resume_at(run.id) == resets_at + _AFTER_RESET_S
        await manager.cancel_auto_resume(run.id)
        await manager.resume_due(resets_at + _AFTER_RESET_S + 1)
        assert len(await _runs(runtime, run.thread_id)) == 1
        restarted: RunManager = RunManager(runtime)
        try:
            await restarted.resume_due(resets_at + _AFTER_RESET_S + 1)
            assert len(await _runs(runtime, run.thread_id)) == 1
        finally:
            await restarted.shutdown()


async def test_a_resume_by_hand_while_the_entry_is_claimed_does_not_double_start() -> None:
    from dotagent.agent.plan_limit_resumes import PlanLimitResume, put
    from dotagent.core.errors import RunConflict

    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        # Another process claimed the entry and is starting the run now.
        await put(
            runtime.store,
            PlanLimitResume(
                run_id=run.id,
                thread_id=run.thread_id,
                due_at=resets_at + _AFTER_RESET_S,
                count=0,
                claimed_at=time.time(),
            ),
        )
        with pytest.raises(RunConflict):
            await manager.resume(run.id)
        assert len(await _runs(runtime, run.thread_id)) == 1


async def test_claiming_takes_one_due_entry_at_a_time() -> None:
    from dotagent.agent.plan_limit_resumes import PlanLimitResume, claim_next, put, stored

    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at)])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        await put(
            runtime.store,
            PlanLimitResume(run_id="other-run", thread_id="other-chat", due_at=resets_at + _AFTER_RESET_S, count=0),
        )
        claimed = await claim_next(runtime.store, resets_at + _AFTER_RESET_S + 1)
        assert claimed is not None and claimed.claimed_at is not None
        # A crash here loses only the claimed one: the other is still kept.
        assert set(await stored(runtime.store)) == {run.id, "other-run"}


async def test_the_count_and_moved_markers_are_written_before_the_run_starts() -> None:
    resets_at: float = time.time() + 3600
    script: _Script = _Script([_limit(resets_at), _STEP, _limit(resets_at + 3600), _FINISH, _FINISH])
    async with _daemon(script) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        await manager.resume_due(resets_at + _AFTER_RESET_S)
        marked: EventRecord | None = await runtime.store.last_event(run.id, "plan_limit_auto_resume")
        assert marked is not None and marked.data["count"] == 1
        went_on: RunRecord = (await _runs(runtime, run.thread_id))[1]
        assert (await _ended(manager, went_on.id)).status == "failed"
        moved: RunRecord = await manager.resume_on(went_on.id, SCRIPTED_MODEL)
        assert await runtime.store.last_event(went_on.id, "resumed_on_model") is not None
        assert (await _ended(manager, moved.id)).status == "done"


async def test_a_plain_resume_after_a_moved_run_never_arms() -> None:
    resets_at: float = time.time() + 3600
    script: _Script = _Script([_limit(resets_at), _limit(resets_at + 3600), _limit(resets_at + 7200)])
    async with _daemon(script) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        moved: RunRecord = await manager.resume_on(run.id, SCRIPTED_MODEL)
        assert (await _ended(manager, moved.id)).status == "failed"
        plain: RunRecord = await manager.resume(moved.id)
        assert (await _ended(manager, plain.id)).status == "failed"
        assert await manager.auto_resume_at(plain.id) is None
        await manager.resume_due(resets_at + 7200 + _AFTER_RESET_S + 1)
        assert len(await _runs(runtime, run.thread_id)) == 3


async def test_a_drop_during_arming_or_firing_is_not_lost() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        # The owner cancels while the firing is being prepared (what it takes back is read again before the start).
        real_interrupted = manager_module.interrupted_calls

        async def cancelling_interrupted(runtime_: Runtime, old: RunRecord):  # type: ignore[no-untyped-def]
            await manager.cancel_auto_resume(run.id)
            return await real_interrupted(runtime_, old)

        manager_module.interrupted_calls = cancelling_interrupted  # type: ignore[method-assign]
        try:
            await manager.resume_due(resets_at + _AFTER_RESET_S + 1)
        finally:
            manager_module.interrupted_calls = real_interrupted  # type: ignore[method-assign]
        assert len(await _runs(runtime, run.thread_id)) == 1


async def test_a_stop_during_arming_is_not_lost() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        real_count = manager._plan_resume_count

        async def stopping_count(run: RunRecord) -> int | None:
            await manager.stop_chat(run.thread_id)
            return await real_count(run)

        manager._plan_resume_count = stopping_count  # type: ignore[method-assign]
        run: RunRecord = await _ended(manager, (await _start(manager)).id)
        assert await manager.auto_resume_at(run.id) is None
        await manager.resume_due(resets_at + _AFTER_RESET_S + 1)
        assert len(await _runs(runtime, run.thread_id)) == 1


@pytest.mark.parametrize("stop", ["chat", "emergency", "cancel"])
async def test_a_stop_or_a_cancel_after_the_last_look_and_before_the_start_wins(stop: str) -> None:
    """The entry is claimed and judged; the start itself still reads, and may ask the model's provider, before the
    new run exists."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        real_resume = manager._resume

        async def late_resume(old: RunRecord, calls: tuple[InterruptedCall, ...], automatic: bool) -> RunRecord:
            if stop == "chat":
                await manager.stop_chat(old.thread_id)
            elif stop == "emergency":
                await manager.emergency_stop()
            else:
                await manager.cancel_auto_resume(old.id)
            return await real_resume(old, calls, automatic)

        manager._resume = late_resume  # type: ignore[method-assign]
        assert await manager.resume_due(resets_at + _AFTER_RESET_S) == 0
        assert [one.id for one in await _runs(runtime, run.thread_id)] == [run.id]
        assert await manager.auto_resume_at(run.id) is None


async def test_a_stop_right_after_the_start_keeps_its_hold_on_the_queue() -> None:
    resets_at: float = time.time() + 3600
    script: _Script = _Script([_limit(resets_at), _FINISH])
    script.gate = asyncio.Event()
    async with _daemon(script) as (runtime, manager, _client):
        run: RunRecord = await _start(manager)
        await manager.queue(
            run.thread_id, "Then the morning figures.", (), "task", SCRIPTED_MODEL, None, "standard", None,
            NO_PICKS, "yolo", False, None, UI_SOURCE,
        )  # fmt: skip
        assert script.gate is not None
        script.gate.set()
        await _ended(manager, run.id)
        real_resume = manager._resume

        async def stopped_resume(old: RunRecord, calls: tuple[InterruptedCall, ...], automatic: bool) -> RunRecord:
            started: RunRecord = await real_resume(old, calls, automatic)
            await manager.stop_chat(old.thread_id)
            # The stopped run is over, and its end has held the queue, before the firing goes on.
            await _ended(manager, started.id)
            return started

        manager._resume = stopped_resume  # type: ignore[method-assign]
        await manager.resume_due(resets_at + _AFTER_RESET_S)
        await _ended(manager, (await _runs(runtime, run.thread_id))[1].id)
        assert await runtime.store.queue_held(run.thread_id)
        assert len(await runtime.store.list_queued(run.thread_id)) == 1


@pytest.mark.parametrize("stop", ["chat", "run", "emergency"])
async def test_a_stop_between_the_end_of_the_run_and_the_arming_is_not_lost(stop: str) -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        real_notes = manager._trace_notes

        async def stopping_notes(run_id: str, answer: str) -> None:
            if stop == "chat":
                await manager.stop_chat((await runtime.store.get_run(run_id)).thread_id)
            elif stop == "run":
                with contextlib.suppress(RunConflict):
                    await manager.stop(run_id)
            else:
                await manager.emergency_stop()
            await real_notes(run_id, answer)

        manager._trace_notes = stopping_notes  # type: ignore[method-assign]
        run: RunRecord = await _ended(manager, (await _start(manager)).id)
        assert await manager.auto_resume_at(run.id) is None


async def test_a_stop_while_the_ending_run_is_still_tidying_is_not_armed_over(monkeypatch: pytest.MonkeyPatch) -> None:
    """The model's work is over, the run's end is not recorded yet (its helpers are being stopped): a Stop there."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):

        async def stopping(run_id: str) -> None:
            await manager.stop_chat((await runtime.store.get_run(run_id)).thread_id)

        monkeypatch.setattr(manager_module, "_settles_detached", lambda *_: True)
        monkeypatch.setattr(manager, "_stop_detached_of", stopping)
        run: RunRecord = await _ended(manager, (await _start(manager)).id)
        assert run.status == "failed"
        assert await manager.auto_resume_at(run.id) is None


async def test_a_start_that_fails_is_tried_three_more_times_and_then_told_once() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)

        async def refused_resume(old: RunRecord, calls: tuple[InterruptedCall, ...], automatic: bool) -> RunRecord:
            raise RunConflict("the model cannot answer", {"run_id": old.id})

        manager._resume = refused_resume  # type: ignore[method-assign]
        now: float = resets_at + _AFTER_RESET_S
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as tells:
            for _ in range(3):
                revision: int = await runtime.store.thread_revision(run.thread_id)
                assert await manager.resume_due(now) == 0
                now += _RETRY_S
                assert await manager.auto_resume_at(run.id) == now
                assert await runtime.store.thread_revision(run.thread_id) > revision
                assert await manager.resume_due(now - 1) == 0
                assert await manager.auto_resume_at(run.id) == now
            assert tells.queue.qsize() == 0
            revision = await runtime.store.thread_revision(run.thread_id)
            assert await manager.resume_due(now) == 0
            assert await manager.auto_resume_at(run.id) is None
            assert await runtime.store.thread_revision(run.thread_id) > revision
            assert await manager.resume_due(now + _RETRY_S) == 0
            assert tells.queue.qsize() == 1
            told: EventRecord = tells.queue.get_nowait()
            assert told.data["title"] == "Görev devam edemedi" and "Şimdi sürdür" in str(told.data["text"])


def _refusing_writes(monkeypatch: pytest.MonkeyPatch, store: Store) -> None:
    async def locked(key: str, update: Callable[[str | None], str]) -> str:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, "kv_update", locked)


@pytest.mark.parametrize("stop", ["run", "chat", "emergency"])
async def test_a_stop_stops_and_holds_when_the_store_refuses_the_write(
    stop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    script: _Script = _Script([_FINISH])
    gate: asyncio.Event = asyncio.Event()
    script.gate = gate
    async with _daemon(script) as (runtime, manager, _client):
        run: RunRecord = await _start(manager)
        await manager.queue(
            run.thread_id, "Then the morning figures.", (), "task", SCRIPTED_MODEL, None, "standard", None,
            NO_PICKS, "yolo", False, None, UI_SOURCE,
        )  # fmt: skip
        _refusing_writes(monkeypatch, runtime.store)
        if stop == "run":
            await manager.stop(run.id)
        elif stop == "chat":
            assert await manager.stop_chat(run.thread_id) == [run.id]
        else:
            assert await manager.emergency_stop() == [run.id]
        assert (await _ended(manager, run.id)).status == "cancelled"
        assert await runtime.store.queue_held(run.thread_id)


@pytest.mark.parametrize("stop", ["chat", "emergency"])
async def test_a_stop_whose_drop_was_not_written_still_keeps_the_task_from_going_on(
    stop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        with monkeypatch.context() as refused:
            _refusing_writes(refused, runtime.store)
            if stop == "chat":
                await manager.stop_chat(run.thread_id)
            else:
                await manager.emergency_stop()
        assert await manager.resume_due(resets_at + _AFTER_RESET_S) == 0
        assert [one.id for one in await _runs(runtime, run.thread_id)] == [run.id]


async def test_a_stop_pressed_just_as_the_run_ends_at_the_limit_is_not_armed_over() -> None:
    """The run has no handle any more and the arming has not begun: the Stop must be noted before its first wait."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (_runtime, manager, _client):
        real_arm = manager._arm_plan_limit_resume
        stops: list[asyncio.Task[None]] = []

        async def arming(run: RunRecord) -> None:
            stops.append(asyncio.create_task(manager.stop(run.id)))
            await asyncio.sleep(0)
            await real_arm(run)

        manager._arm_plan_limit_resume = arming  # type: ignore[method-assign]
        run: RunRecord = await _ended(manager, (await _start(manager)).id)
        await asyncio.gather(*stops, return_exceptions=True)
        assert await manager.auto_resume_at(run.id) is None


async def test_a_stop_still_under_way_keeps_the_entry_from_being_stored() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (_runtime, manager, _client):
        real_count = manager._plan_resume_count
        real_hold = manager._hold_for_owner
        release: asyncio.Event = asyncio.Event()
        stops: list[asyncio.Task[list[str]]] = []

        async def slow_hold(thread_id: str) -> None:
            await release.wait()
            await real_hold(thread_id)

        async def stopping_count(run: RunRecord) -> int | None:
            stops.append(asyncio.create_task(manager.stop_chat(run.thread_id)))
            await asyncio.sleep(0)
            return await real_count(run)

        manager._hold_for_owner = slow_hold  # type: ignore[method-assign]
        manager._plan_resume_count = stopping_count  # type: ignore[method-assign]
        run: RunRecord = await _ended(manager, (await _start(manager)).id)
        assert await manager.auto_resume_at(run.id) is None
        release.set()
        await asyncio.gather(*stops)


async def test_a_refused_move_to_another_model_does_not_stop_later_auto_resumes() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _limit(resets_at + 3600)])) as (_runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        real_go_on = manager._go_on

        async def refused(*_: object) -> RunRecord:
            raise RunConflict("a run is already active on this thread", {})

        manager._go_on = refused  # type: ignore[method-assign]
        with pytest.raises(RunConflict):
            await manager.resume_on(run.id, SCRIPTED_MODEL)
        manager._go_on = real_go_on  # type: ignore[method-assign]
        plain: RunRecord = await manager.resume(run.id)
        assert (await _ended(manager, plain.id)).status == "failed"
        assert await manager.auto_resume_at(plain.id) == resets_at + 3600 + _AFTER_RESET_S


async def test_a_record_that_cannot_be_read_is_put_aside_before_anything_is_written_over_it() -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at)])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        await runtime.store.kv_set("plan_limit_resumes", '{"entries": 3}')
        await manager.stop_chat(run.thread_id)
        assert await runtime.store.kv_get("plan_limit_resumes.unreadable") == '{"entries": 3}'
        await manager.stop_chat(run.thread_id)
        assert await runtime.store.kv_get("plan_limit_resumes.unreadable") == '{"entries": 3}'


async def _told(tells: asyncio.Queue[EventRecord]) -> list[tuple[str, str]]:
    return [
        (str(told.data["title"]), str(told.data["text"])) for told in [tells.get_nowait() for _ in range(tells.qsize())]
    ]


@pytest.mark.parametrize(
    ("call", "goes_on"),
    [
        (
            InterruptedCall(tool="shell", arguments="{}", kind="shell", end="cut_off", result="", flags=("release",)),
            False,
        ),
        (InterruptedCall(tool="browser_act", arguments="{}", kind=None, end="cut_off", result=""), False),
        (InterruptedCall(tool="shell", arguments="{}", kind="shell", end="cut_off", result=""), True),
        (
            InterruptedCall(tool="shell", arguments="{}", kind="shell", end="succeeded", result="", flags=("release",)),
            True,
        ),
    ],
)
async def test_a_run_cut_while_it_may_have_sent_something_waits_for_the_owner(
    monkeypatch: pytest.MonkeyPatch, call: InterruptedCall, goes_on: bool
) -> None:
    """Item 4155: a push with no result may have gone out, and a second one would go too. The daemon's start holds such
    a run back (item 1854); the reset does now as well, and the owner is told and may still go on by hand."""
    resets_at: float = time.time() + 3600

    async def cut(runtime: Runtime, run: RunRecord) -> tuple[InterruptedCall, ...]:
        return (call,)

    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        monkeypatch.setattr(manager_module, "interrupted_calls", cut)
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as tells:
            assert await manager.resume_due(resets_at + _AFTER_RESET_S) == int(goes_on)
            told: list[tuple[str, str]] = await _told(tells.queue)
        assert await manager.auto_resume_at(run.id) is None
        if goes_on:
            assert told == []
            return
        [(title, text)] = told
        assert title == "Görev devam edemedi" and "iki kez olmasın" in text and "Şimdi sürdür" in text
        by_hand: RunRecord = await manager.resume(run.id)
        assert (await _ended(manager, by_hand.id)).status == "done"


@pytest.mark.parametrize(
    ("command", "ended", "goes_on"),
    [("git push origin main", True, True), ("git push origin main", False, False), ("ls", False, True)],
)
async def test_a_helpers_call_cut_by_the_limit_holds_its_parent_and_no_later_message(
    command: str, ended: bool, goes_on: bool
) -> None:
    """Item 4209: a run on the plan tells of a cut call in its events alone, so a push cut there, a helper's too, was
    seen by nobody and could go out twice. The step such a run stores between a call and its result says nothing. A
    command that sends nothing holds nothing back (item 4221)."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH, _FINISH, _FINISH])) as (runtime, manager, _client):
        store: Store = runtime.store
        run: RunRecord = await _limited(manager, resets_at)
        beside = await store.create_thread("Helper", UI_SOURCE)
        helper: RunRecord = await store.create_run(
            beside.id, "Push", "task", SCRIPTED_MODEL, run.id, UI_SOURCE, None, "standard", None, "yolo", False, None,
            None,
        )  # fmt: skip
        await store.add_event(helper.id, "tool_call", {"call_id": "c1", "tool": "shell", "args": {"command": command}})
        await store.add_event(helper.id, "assistant", {"step": 1})
        if ended:
            await store.add_event(helper.id, "tool_result", {"call_id": "c1", "tool": "shell", "ok": True})
        await store.finish_run(helper.id, "failed", "Cut")
        assert await manager.resume_due(resets_at + _AFTER_RESET_S) == int(goes_on)
        if goes_on:
            return
        # The helper's report, told late, does not go on with what waits for the owner.
        manager._untold[run.thread_id] = [
            DetachedHelper(helper_run_id=helper.id, parent_run_id=run.id, thread_id=run.thread_id, step=None, since=1.0)
        ]
        assert await manager.wake_for_helpers(run.thread_id) is None
        manager._untold.clear()
        # Nothing holds the chat's queue: the owner goes on, and a message sent then starts by itself.
        assert not await store.queue_held(run.thread_id)
        assert (await _ended(manager, (await manager.resume(run.id)).id)).status == "done"


@pytest.mark.parametrize(
    ("ran", "shows", "goes_on"),
    # The last goes back to the daemon's own mode, which asks here.
    [("yolo", "ask", "ask"), ("ask", "yolo", "ask"), ("yolo", None, "ask")],
)
async def test_a_run_goes_on_no_freer_than_the_owner_set_its_chat_since(
    ran: str, shows: str | None, goes_on: str
) -> None:
    """Item 4155: a chat the owner set from yolo to ask while its task waited went on in yolo."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, client):
        assert runtime.config.policy.approvals == "ask"
        run: RunRecord = await manager.start(
            GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, ran, False, ()
        )
        assert (await _ended(manager, run.id)).status == "failed"
        kept = await runtime.store.chat_choices(run.thread_id)
        assert kept is not None
        picked = {**kept.model_dump(), "approvals": shows}
        changed: httpx.Response = await client.patch(f"/api/threads/{run.thread_id}", json={"choices": picked})
        assert changed.status_code == 204, changed.text
        assert await manager.resume_due(resets_at + _AFTER_RESET_S) == 1
        resumed: RunRecord = (await _runs(runtime, run.thread_id))[1]
        assert resumed.approvals == goes_on, resumed


async def test_a_chat_that_cannot_be_read_does_not_hold_up_the_others() -> None:
    """Item 4155: one row that does not decode ended the daemon's loop, and no waiting run went on until a restart."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_STEP, _limit(resets_at), _limit(resets_at + 1), _FINISH])) as (
        runtime,
        manager,
        _client,
    ):
        broken: RunRecord = await _limited(manager, resets_at)
        whole: RunRecord = await _limited(manager, resets_at + 1)
        await runtime.store._db.execute(
            'UPDATE messages SET body = \'{"role": "nobody"}\' WHERE thread_id = ? AND seq = 1', (broken.thread_id,)
        )
        await runtime.store._db.commit()
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as tells:
            assert await manager.resume_due(resets_at + 1 + _AFTER_RESET_S) == 1
            [(title, text)] = await _told(tells.queue)
        assert title == "Görev devam edemedi" and "okunamıyor" in text
        assert await manager.auto_resume_at(broken.id) is None
        assert len(await _runs(runtime, whole.thread_id)) == 2


@pytest.mark.parametrize("stopped", [False, True])
async def test_a_resume_by_hand_that_is_refused_leaves_the_run_waiting(stopped: bool) -> None:
    """Item 4155: a tap on Resume now before the reset is refused while the plan's window is still used up, and took the
    run out of the wait all the same. A Stop meanwhile still takes it out."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (_runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        real_go_on = manager._go_on

        async def refused(*_: object) -> RunRecord:
            if stopped:
                await manager.stop_chat(run.thread_id)
            raise RunConflict("the model cannot answer", {})

        manager._go_on = refused  # type: ignore[method-assign]
        for tap in (lambda: manager.resume(run.id), lambda: manager.resume_on(run.id, SCRIPTED_MODEL)):
            with pytest.raises(RunConflict):
                await tap()
            assert await manager.auto_resume_at(run.id) == (None if stopped else resets_at + _AFTER_RESET_S)
        manager._go_on = real_go_on  # type: ignore[method-assign]
        assert await manager.resume_due(resets_at + _AFTER_RESET_S) == int(not stopped)


@pytest.mark.parametrize(("bots", "goes_on"), [("yolo", "yolo"), ("supervised", "supervised"), (None, "ask")])
async def test_the_default_of_a_bots_chat_is_the_bots_mode(bots: ApprovalMode | None, goes_on: str) -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, client):
        agent = await runtime.store.create_agent("Scout", "Finds leads", "", None, bots, (), None, None)
        run: RunRecord = await manager.start_for_agent(
            agent, GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, "standard", None, "yolo", False, (), NO_PICKS
        )
        assert (await _ended(manager, run.id)).status == "failed"
        assert (await runtime.store.get_thread(run.thread_id)).agent_id == agent.id
        kept = await runtime.store.chat_choices(run.thread_id)
        assert kept is not None and kept.approvals == "yolo"
        picked = {**kept.model_dump(), "approvals": None}
        assert (await client.patch(f"/api/threads/{run.thread_id}", json={"choices": picked})).status_code == 204
        assert await manager.resume_due(resets_at + _AFTER_RESET_S) == 1
        assert (await _runs(runtime, run.thread_id))[1].approvals == goes_on


@pytest.mark.parametrize(("shows", "goes_on"), [("ask", "ask"), ("yolo", "yolo"), (None, "ask")])
async def test_a_task_goes_on_no_freer_than_its_chat_was_set_since(shows: ApprovalMode | None, goes_on: str) -> None:
    """Item 4209: the owner sets the mode of the chat, not of the hidden thread its task runs in."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_FINISH, _limit(resets_at), _FINISH])) as (runtime, manager, client):
        chat: RunRecord = await _start(manager)
        assert (await _ended(manager, chat.id)).status == "done"
        lane = await runtime.store.create_lane(chat.thread_id, "Beside", 3)
        assert lane is not None
        await _limited(manager, resets_at, lane.id)
        kept = await runtime.store.chat_choices(chat.thread_id)
        assert kept is not None and kept.approvals == "yolo"
        picked = {**kept.model_dump(), "approvals": shows}
        assert (await client.patch(f"/api/threads/{chat.thread_id}", json={"choices": picked})).status_code == 204
        assert await manager.resume_due(resets_at + _AFTER_RESET_S) == 1
        assert (await _runs(runtime, lane.id))[1].approvals == goes_on


async def test_a_run_started_freer_than_its_chat_goes_on_as_it_ran() -> None:
    """Item 4155: the chat keeps the mode of its first run. A later run of it in yolo, which nobody has set back since,
    asks nothing more once it goes on."""
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_FINISH, _limit(resets_at), _FINISH])) as (runtime, manager, _client):
        first: RunRecord = await manager.start(
            GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "ask", False, ()
        )
        assert (await _ended(manager, first.id)).status == "done"
        await _limited(manager, resets_at, first.thread_id)
        kept = await runtime.store.chat_choices(first.thread_id)
        assert kept is not None and kept.approvals == "ask"
        assert await manager.resume_due(resets_at + _AFTER_RESET_S) == 1
        assert (await _runs(runtime, first.thread_id))[2].approvals == "yolo"


async def test_a_start_that_is_refused_takes_no_waiting_runs_place(monkeypatch: pytest.MonkeyPatch) -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)

        async def refused(*_: object, **__: object) -> tuple[RunRecord, manager_module.RunHandle]:
            raise RunConflict("the chain of runs is too long", {})

        with monkeypatch.context() as patched:
            patched.setattr(manager, "_launch_run", refused)
            async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as tells:
                with pytest.raises(RunConflict):
                    await _start(manager, run.thread_id, SCHEDULE_SOURCE)
                assert await _told(tells.queue) == []
        assert await manager.auto_resume_at(run.id) == resets_at + _AFTER_RESET_S
        assert await manager.resume_due(resets_at + _AFTER_RESET_S) == 1


@pytest.mark.parametrize(("source", "told"), [(SCHEDULE_SOURCE, True), (UI_SOURCE, False)])
async def test_the_owner_hears_when_a_run_they_did_not_start_takes_the_place_of_a_waiting_one(
    source: str, told: bool
) -> None:
    resets_at: float = time.time() + 3600
    async with _daemon(_Script([_limit(resets_at), _FINISH])) as (runtime, manager, _client):
        run: RunRecord = await _limited(manager, resets_at)
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as tells:
            other: RunRecord = await _start(manager, run.thread_id, source)
            words: list[tuple[str, str]] = [one for one in await _told(tells.queue) if one[0] == "Görev devam edemedi"]
        assert await manager.auto_resume_at(run.id) is None
        assert [("başka bir iş" in text) for _, text in words] == ([True] if told else [])
        await _ended(manager, other.id)
