"""A run asked to keep going in the real loop (item 132): the words turn goal mode on when none was chosen (an
explicit off stands, item 3128), the goal checker is told of them, and a finish that stops short of the goal is
sent back to work.

No network and no model service is used: the scripted model plays the run and answers for the review model too.
"""

import asyncio
from collections.abc import Sequence
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from test_run_limits import Played, RecordingProvider, _call, _config, _finish, _played, _session, _turn

from dotagent.agent.review import GOAL_TOOL
from dotagent.config import AppConfig, load_default_config
from dotagent.core.types import JsonObject
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.store.models import RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

ASKED: str = "Gather ten facts about the moon, and do not stop until all ten are gathered."
NOT_ASKED: str = "Gather ten facts about the moon."
# What the checker's question holds when the goal asks to keep going (see ``review._goal_prompt``).
ASKED_PART: str = "The goal asks the agent to keep going until it is done."
SHORT: str = "Four facts are gathered. Shall I go on with the other six?"
WHOLE: str = "All ten facts are gathered."
MISSING: str = "Six of the ten facts are not gathered."
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_TIME_LIMIT_S: float = 60.0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


async def _play(
    login_env: dict[str, str], goal: str, goal_mode: bool | None, turns: Sequence[ScriptedTurn], approvals: str = "ask"
) -> Played:
    """``goal`` as a task with goal mode chosen as ``goal_mode``, played by the scripted model in a throw-away home."""
    model: RecordingProvider = RecordingProvider(ScriptedProvider(_PROVIDER, turns))
    async with _session(_config(0.0, 0, False), login_env, model) as (runtime, manager):
        run: RunRecord = await manager.start(
            goal, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, approvals, goal_mode, ()
        )
        async with asyncio.timeout(_TIME_LIMIT_S):
            record: RunRecord = await manager.wait(run.id)
        return await _played(runtime, model, record)


def _verdict(decision: str, reason: str) -> ScriptedTurn:
    """The scripted check's verdict. The runs here make no call: their goals ask for an answer alone, which the check
    says (item 2097)."""
    return _turn(_call(GOAL_TOOL, {"decision": decision, "reason": reason, "unproven_steps": [], "answer_only": True}))


def _asked_with(played: Played, part: str) -> list[bool]:
    """For each goal check of the run, whether its question held ``part``."""
    return [any(part in message.content for message in check.messages) for check in played.checks]


def _told(played: Played) -> list[bool]:
    """For each goal check of the run, whether its question held the part that says the goal asks to keep going."""
    return [any(ASKED_PART in message.content for message in check.messages) for check in played.checks]


async def test_a_task_not_asked_keeps_the_goal_mode_chosen_and_its_checker_is_not_told(
    login_env: dict[str, str],
) -> None:
    off: Played = await _play(login_env, NOT_ASKED, False, [_finish(SHORT, True)])
    assert not off.record.goal_mode, off.record
    assert (off.record.status, off.record.result) == ("done", SHORT), off.record
    assert off.data("goal_check") == ()
    # Item 3128: turning goal mode off for the run stands even when the goal asks it to keep going.
    asked_off: Played = await _play(login_env, ASKED, False, [_finish(SHORT, True)])
    assert not asked_off.record.goal_mode, asked_off.record
    assert (asked_off.record.status, asked_off.record.result) == ("done", SHORT), asked_off.record
    assert asked_off.data("goal_check") == ()
    on: Played = await _play(
        login_env, NOT_ASKED, True, [_finish(WHOLE, True), _verdict("achieved", "All ten facts are in the answer.")]
    )
    assert on.record.goal_mode, on.record
    assert [check["decision"] for check in on.data("goal_check")] == ["achieved"]
    assert _told(on) == [False]


WAITS: str = "The posts are out; the replies come in over the next hours."
FOLLOW_UPS_PART: str = "FOLLOW-UPS (scheduled runs in this chat, listed by the harness"
# A day ahead, so that the schedule is still to come when the goal check reads it.
FOLLOW_UP: JsonObject = {
    "name": "Read the replies",
    "goal": "Read the replies to the posts and answer each one.",
    "at": (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"),
}


async def test_a_rest_that_waits_on_time_with_no_run_scheduled_is_sent_back_to_schedule_one(
    login_env: dict[str, str],
) -> None:
    """Item 675: the checker's "scheduled" holds only when the harness finds a run scheduled in the chat."""
    played: Played = await _play(
        login_env,
        ASKED,
        None,
        [
            _finish(WAITS, True),
            _verdict("scheduled", "The replies are read later."),
            _finish(WHOLE, True),
            _verdict("achieved", "All ten facts are in the answer."),
        ],
    )
    assert (played.record.status, played.record.result) == ("done", WHOLE), played.record
    assert [check["decision"] for check in played.data("goal_check")] == ["continue", "achieved"]
    assert _asked_with(played, FOLLOW_UPS_PART) == [False, False]
    assert any("schedule_create" in message.content for message in played.steps[1].messages)


async def test_a_rest_that_waits_on_a_run_scheduled_in_the_chat_ends_the_run_as_done(
    login_env: dict[str, str],
) -> None:
    """Item 675: the run schedules the follow-up, the checker is shown it and the run ends done, not failed."""
    played: Played = await _play(
        login_env,
        ASKED,
        None,
        [
            _turn(_call("schedule_create", FOLLOW_UP)),
            _finish(WAITS, True),
            _verdict("scheduled", "The replies are read by the run scheduled tonight."),
        ],
        approvals="yolo",
    )
    assert played.record.status == "done", played.record
    assert played.record.result.startswith(WAITS), played.record
    assert "a scheduled run picks it up" in played.record.result
    assert [(check["decision"], check["final"]) for check in played.data("goal_check")] == [("scheduled", True)]
    assert _asked_with(played, FOLLOW_UPS_PART) == [True]
    assert _asked_with(played, "- Read the replies: next run ") == [True]
    assert _asked_with(played, "its goal: Read the replies to the posts and answer each one.") == [True]


HELD: str = "Gather ten facts about the moon; don't come back without all ten."


async def test_a_condition_holds_the_run_past_its_patience_until_the_goal_is_met(login_env: dict[str, str]) -> None:
    """Item 2200: a goal the run is not to come back without, in a run with a limit, is sent back to work past
    ``[agent] goal_patience`` rounds; the finish that meets it ends the run done."""
    config: AppConfig = _config(120.0, 0, False)
    rounds: int = config.agent.goal_patience + 2
    turns: list[ScriptedTurn] = []
    for _ in range(rounds):
        turns += [_finish(SHORT, True), _verdict("continue", MISSING)]
    turns += [_finish(WHOLE, True), _verdict("achieved", "All ten facts are in the answer.")]
    model: RecordingProvider = RecordingProvider(ScriptedProvider(_PROVIDER, turns))
    async with _session(config, login_env, model) as (runtime, manager):
        run: RunRecord = await manager.start(
            HELD, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "ask", None, ()
        )
        async with asyncio.timeout(_TIME_LIMIT_S):
            record: RunRecord = await manager.wait(run.id)
        played: Played = await _played(runtime, model, record)
    assert (played.record.status, played.record.result) == ("done", WHOLE), played.record
    assert [check["decision"] for check in played.data("goal_check")] == ["continue"] * rounds + ["achieved"]
    assert _told(played) == [True] * (rounds + 1)
    # Past the patience the note asks for the next step, with no excuse.
    assert any("No excuse" in message.content for message in played.steps[-1].messages)


async def test_an_answer_alone_is_achieved_though_the_run_made_a_call_it_does_not_rest_on(
    login_env: dict[str, str],
) -> None:
    """Item 4304: an incidental successful call puts an entry in the record; the honest answer-only verdict was
    refused for naming none, and the run was sent back or failed."""
    played: Played = await _play(
        login_env,
        "Explain in one sentence why the sky is blue.",
        True,
        [
            _turn(_call("list_dir", {"path": "."})),
            _finish("Sunlight is scattered by the air, and blue scatters most.", True),
            _verdict("achieved", "The answer alone reaches the goal; the listing shows nothing of it."),
        ],
        approvals="yolo",
    )
    assert played.record.status == "done", played.record
    assert [check["decision"] for check in played.data("goal_check")] == ["achieved"]
    assert len(played.checks) == 1
    # The incidental call stands in the record the checker was shown, so this is not the empty-record path.
    assert _asked_with(played, "- E1: list_dir") == [True]
