"""A run's goal check tells its causes apart (evidence, a wait on the owner, a provider's refusal, a malformed
verdict, a check that could not run). The scripted model plays the run and the reviewer. No model is called and
nothing is reached outside this machine."""

import asyncio
from collections.abc import Sequence

import pytest
from test_run_limits import Played, _call, _config, _play, _turn

from dotagent.agent.review import GOAL_TOOL
from dotagent.config import AppConfig
from dotagent.evals.types import ScriptedTurn
from dotagent.store.endings import classify_ending
from dotagent.tools.meta import FINISH_TOOL

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Say what the notes are."
ANSWER: str = "The notes are the three lines you wrote."
_TIME_BOX: float = 60.0


@pytest.fixture(scope="module")
def login_env() -> dict[str, str]:
    """These runs only finish, so they need none of a login shell's environment."""
    return {}


def _finish(success: bool, questions: list[dict[str, object]] | None = None) -> ScriptedTurn:
    arguments: dict[str, object] = {"answer": ANSWER, "success": success}
    if questions is not None:
        arguments["questions"] = questions
    return _turn(_call(FINISH_TOOL, arguments))


def _verdict(decision: str, reason: str, evidence: tuple[str, ...] = ()) -> ScriptedTurn:
    body: dict[str, object] = {
        "decision": decision,
        "reason": reason,
        "unproven_steps": [],
        "answer_only": decision == "achieved" and not evidence,
    }
    if evidence:
        body["evidence"] = list(evidence)
    return _turn(_call(GOAL_TOOL, body))


def _cause(played: Played) -> str:
    finished = played.data("run_finished")
    assert len(finished) == 1
    reason = finished[0]["end_reason"]
    assert isinstance(reason, str)
    assert classify_ending(played.record.status, played.record.result, played.record.end_reason) == reason
    return reason


async def _run(login_env: dict[str, str], turns: Sequence[ScriptedTurn], goal_mode: bool, patience: int = 4) -> Played:
    config: AppConfig = _config(0, 0, False)
    config = config.model_copy(update={"agent": config.agent.model_copy(update={"goal_patience": patience})})
    async with asyncio.timeout(_TIME_BOX):
        return await _play(config, login_env, goal_mode, turns)


async def test_a_finish_that_claims_success_while_a_question_is_pending_waits_on_the_owner(
    login_env: dict[str, str],
) -> None:
    """Goal mode off and on: success is not reached while a question the finish named is still pending, and a blocked
    verdict with nothing pending is not a wait."""
    questions: list[dict[str, object]] = [{"question": "Which domain should the notes go under?"}]
    off: Played = await _run(login_env, [_finish(True, questions)], False)
    assert off.record.status == "done"
    assert _cause(off) == "owner_wait"
    assert off.data("run_finished")[0]["pending_questions"] == 1
    assert off.data("run_finished")[0]["waiting"] is True
    on: Played = await _run(
        login_env,
        [_finish(True, questions), _verdict("blocked", "Which domain is the owner's decision.")],
        True,
    )
    assert on.record.status == "done"
    assert _cause(on) == "owner_wait"
    assert on.data("run_finished")[0]["pending_questions"] == 1
    bare: Played = await _run(
        login_env,
        [_finish(False), _verdict("blocked", "nothing more can be done from here.")],
        True,
        patience=0,
    )
    assert bare.record.status == "failed"
    assert _cause(bare) == "unmet_evidence"
    assert bare.data("run_finished")[0].get("waiting") is not True


async def test_a_provider_that_refuses_the_check_is_not_an_absent_check(login_env: dict[str, str]) -> None:
    played: Played = await _run(login_env, [_finish(True), ScriptedTurn(text="", calls=(), finish="refusal")], True)
    assert played.record.status == "failed"
    assert _cause(played) == "provider_refusal"
    assert "the model provider refused the check" in played.record.result
    assert played.data("goal_check")[-1]["cause"] == "provider_refusal"


@pytest.mark.parametrize(
    "trouble",
    [
        ScriptedTurn(text="", calls=(), finish="refusal"),
        ScriptedTurn(text="", calls=(), fault="unavailable"),
    ],
    ids=["provider_refusal", "unavailable"],
)
async def test_a_check_that_faults_leaves_a_failed_ending_as_the_agent_ended_it(
    login_env: dict[str, str], trouble: ScriptedTurn
) -> None:
    """The agent finished without success, then the check itself faulted: the run stays the agent's failure (item 2981).
    Its answer carries no note of the check, it is stored ``failed`` for the agent's own reason, and the fault is kept
    on the ``goal_check`` event."""
    played: Played = await _run(login_env, [_finish(False), trouble], True)
    assert played.record.status == "failed"
    assert _cause(played) == "failed"
    assert played.record.result == ANSWER
    assert played.data("goal_check")[-1]["decision"] == "error"
