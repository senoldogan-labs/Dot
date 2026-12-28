"""What the owner lets drop, noticed beside the run that answers (item 4367), and a plan Dot comes back to by itself
(item 4366), through the real manager, loop, store and scheduler. A scripted model answers the runs and the listening;
nothing leaves the Mac."""

import asyncio
import json
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import pytest

from dotagent.agent.manager import RunManager
from dotagent.agent.noticing import notice
from dotagent.config import AppConfig, load_default_config
from dotagent.core.paths import failsafe_path
from dotagent.core.types import JsonObject
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.scheduler.plans import schedule_timing
from dotagent.scheduler.runner import Scheduler
from dotagent.server import UI_SOURCE, VOICE_SOURCE
from dotagent.store.models import MemoryRecord, RunRecord, ScheduleRecord
from dotagent.tools.shell import read_login_env

pytestmark = [pytest.mark.asyncio, pytest.mark.listens]

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 30.0
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Good.", "success": True}),)
)


class _Listener(ScriptedProvider):
    """Ends every run at once, and answers each listening with the next of ``heard``."""

    def __init__(self, heard: list[JsonObject]) -> None:
        super().__init__(_PROVIDER, [_FINISH] * 20)
        self._heard: list[JsonObject] = heard
        self.listened: list[str] = []

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.session_key != "notice":
            return await super().complete(request, sink)
        self.listened.append(request.messages[-1].content)
        said: ScriptedTurn = ScriptedTurn(text=f"```json\n{json.dumps(self._heard.pop(0))}\n```", calls=())
        return await ScriptedProvider(_PROVIDER, [said]).complete(request, sink)


@asynccontextmanager
async def _listening(model: _Listener) -> AsyncIterator[tuple[Runtime, RunManager]]:
    config: AppConfig = eval_config(load_default_config())
    config = config.model_copy(
        update={
            "memory": config.memory.model_copy(update={"notice": True}),
            "models": config.models.model_copy(update={"main": SCRIPTED_MODEL}),
        }
    )
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, await read_login_env(10.0, ()))
        manager: RunManager = RunManager(runtime)
        try:
            await runtime.router.register(_PROVIDER, model)
            yield runtime, manager
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


async def _said(manager: RunManager, text: str, thread_id: str | None, source: str) -> RunRecord:
    """The ended run of the message ``text``, once what was listened for beside it is kept."""
    run: RunRecord = await manager.start(
        text, "task", SCRIPTED_MODEL, thread_id, source, None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_WAIT_S):
        ended: RunRecord = await manager.wait(run.id)
        await asyncio.gather(*manager._listening)
    return ended


async def test_what_is_let_drop_is_kept_and_what_is_settled_is_let_go() -> None:
    model: _Listener = _Listener(
        [
            {
                "notes": [{"kind": "profile", "text": "The user cannot eat peanuts."}],
                "back": [{"name": "Back pain", "what": "Their back hurts.", "toward": None, "ask_on": _day(4)}],
            },
            {
                "settled": ["not one of Dot's"],
                "back": [{"name": "Late", "what": "A plan of today.", "toward": _day(0)}],
            },
        ]
    )
    async with _listening(model) as (runtime, manager):
        first: RunRecord = await _said(manager, "No peanuts for me; my back hurts. 5 km in miles?", None, UI_SOURCE)
        notes: list[MemoryRecord] = await runtime.store.told_of_the_owner(9)
        assert [(note.content, note.kind, note.tainted) for note in notes] == [
            ("The user cannot eat peanuts.", "profile", False)
        ]
        [kept] = await runtime.store.list_schedules()
        assert (kept.thread_id, kept.repeats, "Their back hurts." in kept.goal) == (first.thread_id, False, True)
        model._heard[0]["settled"] = [kept.id, "sch_not_there"]
        await _said(manager, "My back is fine again, by the way.", first.thread_id, UI_SOURCE)
        # What is known and kept is shown, so that neither is kept twice; a day that is here is come back to by nobody.
        assert "The user cannot eat peanuts." in model.listened[1] and kept.id in model.listened[1]
        assert await runtime.store.list_schedules() == []
        # Nobody's words but the owner's, sent in the app, are listened to.
        await _said(manager, "My back is fine again, by the way.", None, EVAL_SOURCE)
        assert len(model.listened) == 2


async def test_a_message_is_listened_to_once_asks_as_it_was_said_and_not_under_the_emergency_stop() -> None:
    back: JsonObject = {"back": [{"name": "Phone", "what": "They weigh a new phone.", "ask_on": _day(3)}]}
    model: _Listener = _Listener([{}, back])
    async with _listening(model) as (runtime, manager):
        run: RunRecord = await _said(manager, "Sum up my week, please.", None, UI_SOURCE)
        aloud: tuple[str, ...] = ("Sum up my week, please.", "I weigh a new phone.")
        await asyncio.to_thread(failsafe_path().touch)
        await notice(runtime, run.id, VOICE_SOURCE, ("I weigh a new car.",), deque())
        await asyncio.to_thread(failsafe_path().unlink)
        assert len(model.listened) == 1
        heard: deque[tuple[str, str]] = deque([(run.thread_id, aloud[0])])
        await notice(runtime, run.id, VOICE_SOURCE, aloud, heard)
        # A run that goes on from this one carries its words: the plan the owner deletes is not made again.
        await notice(runtime, run.id, UI_SOURCE, aloud, heard)
        assert len(model.listened) == 2 and aloud[0] not in model.listened[1]
        [kept] = await runtime.store.list_schedules()
        # Spoken into a typed run, and its firings ask before they send all the same.
        assert kept.options.made_by_run is not None and kept.options.made_by_run.spoken


async def test_a_plan_told_once_is_come_back_to_in_its_chat_until_the_eve() -> None:
    toward: str = _day(10)
    plan: str = "A trip to Oulu, three nights."
    model: _Listener = _Listener([{"back": [{"name": "Oulu", "what": plan, "toward": toward, "ask_on": None}]}])
    async with _listening(model) as (runtime, manager):
        told: RunRecord = await _said(manager, "I am off to Oulu in ten days.", None, UI_SOURCE)
        [kept] = await runtime.store.list_schedules()
        assert (kept.options.toward, kept.repeats, kept.thread_id) == (toward, True, told.thread_id)
        assert plan in kept.goal and schedule_timing(kept, runtime.schedule_zone).endswith(f"until {toward}")
        ahead: list[int] = []
        while (due := (await runtime.store.get_schedule(kept.id)).next_run_at) is not None:
            on: datetime = datetime.fromtimestamp(due, tz=runtime.schedule_zone)
            ahead.append((datetime.fromisoformat(toward).date() - on.date()).days)
            before: set[str] = {run.id for run in await runtime.store.list_runs(20, None)}
            # One of its own for each look: the days between two of them are not lived here.
            await Scheduler(runtime, manager).tick(due + 5)
            [look] = [run for run in await runtime.store.list_runs(20, None) if run.id not in before]
            async with asyncio.timeout(_WAIT_S):
                ended: RunRecord = await manager.wait(look.id)
            assert (ended.source, ended.thread_id, ended.status) == (SCHEDULE_SOURCE, told.thread_id, "done")
        assert 2 <= len(ahead) <= 4 and ahead == sorted(set(ahead), reverse=True) and ahead[-1] == 1
        over: ScheduleRecord = await runtime.store.get_schedule(kept.id)
        assert not over.enabled
        # A look of Dot's own is no message of the owner's.
        assert len(model.listened) == 1


def _day(ahead: int) -> str:
    return (datetime.now().astimezone() + timedelta(days=ahead)).date().isoformat()
