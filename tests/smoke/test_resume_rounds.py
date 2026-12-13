"""A run the owner resumes by hand has its goal-check rounds afresh (item 3070), in the real loop with a scripted
model: one that failed with "the goal is still not reached after N rounds" restored the rounds as spent, and its first
finish was failed again at once. A run the daemon resumes on its own keeps them."""

import asyncio

import pytest
import pytest_asyncio
from test_keep_going import MISSING, NOT_ASKED, SHORT, WHOLE, _verdict
from test_run_limits import RecordingProvider, _config, _finish, _session

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.llm.router import parse_model_ref
from dotagent.store.models import RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 60.0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _one_round() -> AppConfig:
    """An owner whose goal check sends a run back once and then gives up."""
    config: AppConfig = _config(0.0, 0, False)
    return config.model_copy(update={"agent": config.agent.model_copy(update={"goal_patience": 1})})


async def _failed_on_its_rounds(manager: RunManager) -> RunRecord:
    run: RunRecord = await manager.start(
        NOT_ASKED, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "ask", True, ()
    )
    async with asyncio.timeout(_WAIT_S):
        failed: RunRecord = await manager.wait(run.id)
    assert failed.status == "failed", failed
    assert "still not reached after 1 rounds" in failed.result, failed.result
    return failed


def _first_round_then_the_resumed_run() -> ScriptedProvider:
    return ScriptedProvider(
        _PROVIDER,
        [
            # The run: sent back once, then its patience is spent.
            _finish(SHORT, True),
            _verdict("continue", MISSING),
            _finish(SHORT, True),
            _verdict("continue", MISSING),
            # Its resumption: the check finds the goal missing at its first finish, and then reached.
            _finish(SHORT, True),
            _verdict("continue", MISSING),
            _finish(WHOLE, True),
            _verdict("achieved", "All ten facts are in the answer."),
        ],
    )


async def test_a_run_the_owner_resumes_after_its_rounds_ran_out_is_sent_back_again_before_it_fails(
    login_env: dict[str, str],
) -> None:
    model: RecordingProvider = RecordingProvider(_first_round_then_the_resumed_run())
    async with _session(_one_round(), login_env, model) as (_, manager):
        failed: RunRecord = await _failed_on_its_rounds(manager)
        resumed: RunRecord = await manager.resume(failed.id)
        async with asyncio.timeout(_WAIT_S):
            ended: RunRecord = await manager.wait(resumed.id)
        assert (ended.status, ended.result) == ("done", WHOLE), ended


async def test_a_run_the_daemon_resumes_on_its_own_keeps_the_rounds_it_had_spent(login_env: dict[str, str]) -> None:
    model: RecordingProvider = RecordingProvider(_first_round_then_the_resumed_run())
    async with _session(_one_round(), login_env, model) as (_, manager):
        failed: RunRecord = await _failed_on_its_rounds(manager)
        resumed: RunRecord = await manager._resume(failed, (), True)
        async with asyncio.timeout(_WAIT_S):
            ended: RunRecord = await manager.wait(resumed.id)
        assert ended.status == "failed", ended
        assert "still not reached after 1 rounds" in ended.result, ended.result
