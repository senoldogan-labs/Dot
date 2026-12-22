"""What a run's calls showed goes on with the run that resumes it (item 3786), in the real loop with a scripted model:
the act nobody looked at after it, that the run used tools at all, and a finish sent back just before a stop."""

import asyncio

import pytest
import pytest_asyncio
from test_keep_going import MISSING, NOT_ASKED, SHORT, _verdict
from test_resume_rounds import _one_round
from test_run_limits import RecordingProvider, _call, _config, _finish, _session, _turn, _write

from dotagent.agent import loop
from dotagent.agent.loop import NO_TOOL_NOTE, AgentRun
from dotagent.agent.loop_state import LoopState, load_loop_state
from dotagent.config import load_default_config
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import Message
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools import files
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 60.0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@pytest.mark.parametrize("automatic", [True, False])
async def test_a_file_written_before_the_cut_and_never_looked_at_holds_the_end_of_the_resumed_run(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, automatic: bool
) -> None:
    # The write's own read back does not hold what was written, so the file waits for a look (item 2568).
    monkeypatch.setattr(files, "_held_bytes", lambda path, most: b"short")
    # The model has no reply after the write, so the run fails there, as a run cut off after a step does.
    model: RecordingProvider = RecordingProvider(ScriptedProvider(_PROVIDER, [_turn(_write("notes.txt"))]))
    async with _session(_config(0.0, 0, False), login_env, model) as (runtime, manager):
        run: RunRecord = await manager.start(
            "Write notes.", "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "yolo", False, ()
        )
        async with asyncio.timeout(_WAIT_S):
            failed: RunRecord = await manager.wait(run.id)
        assert failed.status == "failed", failed
        spent: int = len(model.requests)
        model._script = ScriptedProvider(
            _PROVIDER,
            [
                # Before, these words alone ended the resumed run done: it had used no tool of its own.
                ScriptedTurn(text="The notes are written.", calls=()),
                _finish("The notes are written.", True),
                _turn(_call("read_file", {"path": "notes.txt"})),
                _finish("The notes are written.", True),
            ],
        )
        resumed: RunRecord = await manager._resume(failed, (), automatic)
        async with asyncio.timeout(_WAIT_S):
            ended: RunRecord = await manager.wait(resumed.id)
        assert (ended.status, ended.result) == ("done", "The notes are written."), ended
        assert any(message.content == NO_TOOL_NOTE for message in model.requests[spent + 1].messages)
        reminders: list[EventRecord] = await runtime.store.events_of_kind(ended.id, loop.EVIDENCE_REMINDER_EVENT, 10)
        assert len(reminders) == 1, reminders
        assert "notes.txt" in str(reminders[0].data)


async def test_a_stop_right_after_a_finish_was_sent_back_keeps_the_round_it_spent(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stored = loop._stored_note

    async def stopped_with_the_note(agent: AgentRun, text: str) -> Message:
        note: Message = await stored(agent, text)
        if MISSING in text:
            agent.cancel.set()
        return note

    monkeypatch.setattr(loop, "_stored_note", stopped_with_the_note)
    script: list[ScriptedTurn] = [_finish(SHORT, True), _verdict("continue", MISSING)]
    model: RecordingProvider = RecordingProvider(ScriptedProvider(_PROVIDER, script))
    async with _session(_one_round(), login_env, model) as (runtime, manager):
        run: RunRecord = await manager.start(
            NOT_ASKED, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "ask", True, ()
        )
        async with asyncio.timeout(_WAIT_S):
            ended: RunRecord = await manager.wait(run.id)
        assert ended.status == "cancelled", ended
        state: LoopState | None = await load_loop_state(runtime.store, run.id)
        assert state is not None and state.sent_back == 1, state
