"""Item 4313: the owner's message ends the reply the model writes on the plan, and nothing that may be half done."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from tests.unit.test_claude_code_hold import _follow, _input

from dotagent.claude_code.run import _CUT_AMISS, _MEANWHILE, _Record, _Step, _watched_call
from dotagent.claude_code.stream import CallAnswered, Result, StepBegan, StepClosed, StepFinished, read_line
from dotagent.llm.types import ToolCall
from dotagent.tools.base import ok
from dotagent.tools.meta import FinishArgs

pytestmark = pytest.mark.asyncio


def _writing(**quiet: Any) -> Any:
    """A run whose model is in the middle of a reply."""
    follow: Any = _follow()
    follow.agent.runtime.store.add_run_tokens = AsyncMock()
    follow.quiet.finished = None
    follow.agent.run.model, follow.agent.run.speed = "sonnet", "standard"
    follow.__dict__.update(interrupts=True, cuts=0, step=_Step(0.0, 0.0, 1, 0), stream=AsyncMock())
    follow.quiet.__dict__.update(quiet)
    return follow


def _sent(follow: Any) -> list[str]:
    """What went to the program: ``interrupt``, or a message's words."""
    lines: list[dict[str, Any]] = [json.loads(line) for line in follow.stdin.lines]
    return [
        line["request"]["subtype"] if line["type"] == "control_request" else line["message"]["content"][0]["text"]
        for line in lines
    ]


def _cut_turn() -> Result:
    return Result("ses-1", True, "error_during_execution", "", "", True)


async def test_the_reply_is_ended_before_the_message_is_sent_and_once_for_two() -> None:
    follow: Any = _writing()
    await follow.steer(_input("and the tide"))
    await follow.steer(_input("and the wind"))
    assert _sent(follow) == ["interrupt", f"and the tide\n\n{_MEANWHILE}", f"and the wind\n\n{_MEANWHILE}"]


@pytest.mark.parametrize("quiet", [{"working": 1}, {"acted": True}])
async def test_a_reply_that_called_a_tool_is_not_ended(quiet: dict[str, object]) -> None:
    follow: Any = _writing(**quiet)
    await follow.steer(_input("and the tide"))
    assert _sent(follow) == [f"and the tide\n\n{_MEANWHILE}"]


async def test_a_note_of_dots_and_a_reaction_end_nothing() -> None:
    follow: Any = _writing()
    wait: asyncio.Task[None] = asyncio.create_task(follow.quiet.owner.news_arrival())
    await follow.steer(_input("a helper is done", of_dot=True))
    await follow.steer(_input("hold on", reaction="hold"))
    await follow.steer(_input("the owner reacted", reaction="note"))
    await asyncio.sleep(0)
    assert not wait.done()
    # Its report ends a wait of the run's all the same, on the plan as well (item 4406).
    await follow.steer(_input("what the helper found", of_dot=True, helper_run_id="run_h"))
    async with asyncio.timeout(1):
        await wait
    assert "interrupt" not in _sent(follow)


async def test_an_older_program_is_asked_to_end_nothing() -> None:
    """Its first line does not say that it can be: a message waits for its reply, and Dot for its closing words."""
    line: str = json.dumps({"type": "system", "subtype": "init", "mcp_servers": [{"name": "d", "status": "connected"}]})
    writing, finishing = _writing(), _finishing()
    for follow in (writing, finishing):
        follow.door = "d"
        await follow.seen(read_line(line))
    await writing.steer(_input("and the tide"))
    await finishing.seen(StepClosed())
    await finishing.seen(CallAnswered())
    assert (_sent(writing), _sent(finishing)) == ([f"and the tide\n\n{_MEANWHILE}"], [])


async def test_an_answer_to_a_question_carries_the_line_too_as_it_ends_the_reply() -> None:
    follow: Any = _writing()
    await follow.steer(_input("the second one", question_id="q1"))
    assert _sent(follow) == ["interrupt", f"the second one\n\n{_MEANWHILE}"]


async def test_a_word_that_ends_a_rest_carries_the_line_as_it_may_end_the_reply_to_what_waited() -> None:
    follow: Any = _writing()
    follow.__dict__.update(step=None, weigh_session=lambda tokens: None)
    await follow.steer(_input("hold on", reaction="hold"))
    await follow.steer(_input("a helper is done", of_dot=True))
    follow.pending.clear()
    follow.quiet.resting_since = 1.0
    await follow.steer(_input("go on"))
    follow.pending.pop(0)  # the program takes the note first, and begins to answer it
    await follow.reply(StepBegan(10, 0))
    assert _sent(follow)[-3:] == ["a helper is done", f"go on\n\n{_MEANWHILE}", "interrupt"]


async def test_a_word_that_ends_a_hold_whose_answer_is_being_written_carries_the_line() -> None:
    follow: Any = _writing()
    await follow.steer(_input("hold on", reaction="hold"))
    follow.pending.clear()
    await follow.steer(_input("go on, and the tide"))
    assert _sent(follow)[-2:] == ["interrupt", f"go on, and the tide\n\n{_MEANWHILE}"]


async def test_a_message_that_came_before_the_reply_began_ends_it_as_it_begins() -> None:
    follow: Any = _writing(owner=SimpleNamespace(sent=lambda whose, written: None, taken=lambda whose: None))
    follow.__dict__.update(step=None, weigh_session=lambda tokens: None)
    await follow.steer(_input("and the tide"))
    assert _sent(follow) == [f"and the tide\n\n{_MEANWHILE}"]
    await follow.reply(StepBegan(10, 0))
    assert _sent(follow)[-1] == "interrupt" and follow.quiet.cutting


async def test_the_cut_turn_is_no_failure_and_its_half_words_are_dropped() -> None:
    follow: Any = _writing()
    follow.step_ended = AsyncMock()
    await follow.steer(_input("and the tide"))
    await follow.reply(StepFinished("", 0))
    await follow.reply(StepClosed())
    assert follow.stream.await_args.args[0].kind == "reset" and follow.step is None
    assert await follow.result(_cut_turn()) is False
    assert not follow.quiet.cutting and follow.cuts == 0
    follow.step_ended.assert_not_awaited()
    follow.runtime.store.add_run_tokens.assert_awaited_once_with("run_1", 1, 0)
    assert _CUT_AMISS not in _sent(follow)


async def test_where_the_messages_own_turn_was_cut_the_model_is_told_to_go_on() -> None:
    follow: Any = _writing()
    await follow.steer(_input("and the tide"))
    follow.pending.clear()  # the program took it in, and then read the interrupt
    assert await follow.result(_cut_turn()) is False
    assert _sent(follow)[-1] == _CUT_AMISS


async def test_a_call_that_comes_as_the_reply_is_ended_is_not_begun() -> None:
    follow: Any = _writing(cutting=True)
    run: AsyncMock = AsyncMock()
    record: _Record = AsyncMock()
    call: ToolCall = ToolCall(id="c1", name="shell", arguments={"command": "true"})
    result = await _watched_call(follow.quiet, record, AsyncMock(), follow.agent, run, call)
    assert result.is_error and "came first" in result.text
    run.assert_not_awaited()


def _finishing(**quiet: Any) -> Any:
    """A run whose model's reply called finish, and finish stands."""
    follow: Any = _writing(finished=FinishArgs(success=True, answer="done"), **quiet)
    follow.step.kinds, follow.step.tools, follow.step.stop_reason = {0: "tool"}, ["finish"], "tool_use"
    follow.__dict__.update(taken=1, taken_since_step=False)
    follow.step_ended = AsyncMock()
    return follow


async def test_the_turn_is_ended_once_the_finish_is_read_and_its_reply_closed_in_either_order() -> None:
    for events in ([StepClosed(), CallAnswered()], [CallAnswered(), StepClosed()]):
        follow: Any = _finishing()
        for event in events:
            assert _sent(follow) == []
            assert await follow.seen(event) is False
        assert _sent(follow) == ["interrupt"]
        assert await follow.result(_cut_turn()) is True


async def test_a_turn_with_more_to_do_after_its_finish_goes_on() -> None:
    beside: Any = _finishing()
    beside.step.kinds, beside.step.tools = {0: "tool", 1: "tool"}, ["finish", "shell"]
    dropped: Any = _finishing()
    dropped.quiet.finished = None
    read: Any = _finishing()
    read.taken_since_step = True
    for follow in (beside, dropped, read, _finishing(working=1), _finishing(held_since=1.0)):
        await follow.seen(StepClosed())
        await follow.seen(CallAnswered())
        assert _sent(follow) == []


async def test_a_message_that_comes_as_the_turn_is_ended_is_waited_for() -> None:
    follow: Any = _finishing()
    await follow.seen(StepClosed())
    await follow.seen(CallAnswered())
    await follow.steer(_input("and the tide"))
    assert _sent(follow) == ["interrupt", f"and the tide\n\n{_MEANWHILE}"]
    assert await follow.result(_cut_turn()) is False
    assert _CUT_AMISS not in _sent(follow)


async def test_a_fast_run_that_ends_by_its_finish_still_says_why_it_was_not_fast() -> None:
    follow: Any = _finishing()
    follow.agent.run.speed = "fast"
    await follow.seen(StepClosed())
    await follow.seen(CallAnswered())
    assert await follow.result(Result("ses-1", True, "error_during_execution", "", "extra_usage_disabled", True))
    assert follow.fast_off == "extra_usage_disabled"


async def test_delegates_that_end_together_close_their_steps_one_after_the_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The plan is read and written whole: closed at once, the second write undid the first (issue #3922)."""
    at_work: int = 0
    most: int = 0

    async def closes(agent: object, outcomes: object) -> None:
        nonlocal at_work, most
        at_work += 1
        most = max(most, at_work)
        await asyncio.sleep(0)
        at_work -= 1

    monkeypatch.setattr("dotagent.claude_code.run.close_delegated_steps", closes)
    follow: Any = _writing()
    outcome: Any = SimpleNamespace(result=ok("done"), action=None)
    call: ToolCall = ToolCall(id="c1", name="delegate", arguments={"goal": "a part"})
    record: Any = SimpleNamespace(called=lambda outcome, result: None)
    run: AsyncMock = AsyncMock(return_value=outcome)
    await asyncio.gather(*(_watched_call(follow.quiet, record, AsyncMock(), follow.agent, run, call) for _ in range(3)))
    assert most == 1
