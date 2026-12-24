"""A goal that only points at the turn before it, in the real loop with a scripted model (item 4053): Dot ends a
turn offering two things, the owner says "evet, ikincisi", and the goal checker is shown the offer in a BEFORE
part, so the run ends done with one check. On main the checker's question held no trace of the offer."""

import asyncio
import time

import pytest
import pytest_asyncio
from test_keep_going import _verdict
from test_run_limits import RecordingProvider, _call, _config, _finish, _played, _session, _turn

from dotagent.agent.manager import RunManager
from dotagent.agent.resume import RESUME_SOURCE
from dotagent.config import load_default_config
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime
from dotagent.store.models import RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 60.0
_FIRST: str = "Rapor için iki yol öner."
_OFFER: str = "İki yol var: 1. raporu kısaltayım, 2. tabloyu ekleyeyim. Hangisini yapayım?"
_DONE: str = "Tabloyu ekledim."


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


async def test_a_goal_pointing_at_the_offer_before_it_is_checked_with_the_offer(login_env: dict[str, str]) -> None:
    model: RecordingProvider = RecordingProvider(
        ScriptedProvider(
            _PROVIDER,
            [
                _finish(_OFFER, True),
                _verdict("achieved", "İki yol önerildi ve hangisi soruldu."),
                _finish(_DONE, True),
                _verdict("achieved", "Önerilen ikinci yol, tabloyu eklemek, yapıldı."),
            ],
        )
    )
    async with _session(_config(0.0, 0, False), login_env, model) as (runtime, manager):
        first: RunRecord = await manager.start(
            _FIRST, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "ask", True, ()
        )
        async with asyncio.timeout(_WAIT_S):
            first_done: RunRecord = await manager.wait(first.id)
        second: RunRecord = await manager.start(
            "evet, ikincisi",
            "task",
            SCRIPTED_MODEL,
            first_done.thread_id,
            EVAL_SOURCE,
            None,
            None,
            "standard",
            None,
            "ask",
            True,
            (),
        )
        async with asyncio.timeout(_WAIT_S):
            record: RunRecord = await manager.wait(second.id)
        played = await _played(runtime, model, record)
        assert (first_done.status, first_done.result) == ("done", _OFFER), first_done
        assert (record.status, record.result) == ("done", _DONE), record
        # One check for each run: the second was not sent back for a goal it could not read.
        assert [(check["decision"], check["final"]) for check in played.data("goal_check")] == [("achieved", True)]
        assert len(played.checks) == 2
        first_asked: str = "\n".join(message.content for message in played.checks[0].messages)
        second_asked: str = "\n".join(message.content for message in played.checks[1].messages)
        assert "<<BEFORE" not in first_asked
        assert "<<BEFORE" in second_asked and _FIRST in second_asked and _OFFER in second_asked


async def _stopped(runtime: Runtime, manager: RunManager, run: RunRecord) -> RunRecord:
    """``run`` stopped by the owner while its first call runs."""
    deadline: float = time.monotonic() + _WAIT_S
    while not await runtime.store.events_of_kind(run.id, "tool_call", 1):
        assert time.monotonic() < deadline, "the run never made its call"
        await asyncio.sleep(0.05)
    manager.cancel(run.id)
    async with asyncio.timeout(_WAIT_S):
        return await manager.wait(run.id)


async def test_turns_that_were_stopped_and_went_on_are_checked_the_same_way(login_env: dict[str, str]) -> None:
    """Continue makes a run that holds none of the owner's words: the check follows it back to the message it began
    with, both for the turn before the goal and for the goal's own run."""
    works: ScriptedTurn = _turn(_call("shell", {"command": "sleep 300"}))
    model: RecordingProvider = RecordingProvider(
        ScriptedProvider(
            _PROVIDER,
            [
                works,
                _finish(_OFFER, True),
                _verdict("achieved", "İki yol önerildi ve hangisi soruldu."),
                works,
                _finish(_DONE, True),
                _verdict("achieved", "Önerilen ikinci yol, tabloyu eklemek, yapıldı."),
            ],
        )
    )
    async with _session(_config(0.0, 0, False), login_env, model) as (runtime, manager):
        thread_id: str | None = None
        ended: list[RunRecord] = []
        for goal in (_FIRST, "evet, ikincisi"):
            run: RunRecord = await manager.start(
                goal, "task", SCRIPTED_MODEL, thread_id, EVAL_SOURCE, None, None, "standard", None, "yolo", True, ()
            )
            stopped: RunRecord = await _stopped(runtime, manager, run)
            assert stopped.status == "cancelled", stopped
            resumed: RunRecord = await manager.resume(run.id)
            assert (resumed.source, resumed.owner_words) == (RESUME_SOURCE, ())
            async with asyncio.timeout(_WAIT_S):
                ended.append(await manager.wait(resumed.id))
            thread_id = run.thread_id
        assert [(record.status, record.result) for record in ended] == [("done", _OFFER), ("done", _DONE)], ended
        played = await _played(runtime, model, ended[1])
        assert len(played.checks) == 2
        first_asked: str = "\n".join(message.content for message in played.checks[0].messages)
        second_asked: str = "\n".join(message.content for message in played.checks[1].messages)
        assert "<<BEFORE" not in first_asked
        assert f"The owner wrote:\n{_FIRST}\n\nDot answered:\n{_OFFER}" in second_asked
