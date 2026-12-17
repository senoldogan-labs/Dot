"""A question a run leaves on the chat tells the user it is there (item 797): the notification is best-effort and the
question itself is still kept when it fails."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.agent.approvals import ApprovalOutcome
from dotagent.agent.executor import ToolOutcome
from dotagent.agent.verify import new_facts, record_ids, render_facts, with_outcomes
from dotagent.events import SYSTEM_RUN_ID
from dotagent.llm.types import ToolCall
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.runtime import Runtime
from dotagent.tools.context import AskMode, ToolContext
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL, NOTIFY_TOOL, build_meta_tools


def _context(runtime: Any, questions: AskMode = "leave") -> ToolContext:
    return ToolContext(
        runtime=cast(Runtime, runtime),
        browser=cast(Any, None),
        run_id="run-1",
        agent_id=None,
        thread_id="thread-1",
        mode="task",
        approvals="yolo",
        questions=questions,
        workspace=Path(),
        gate=cast(Any, SimpleNamespace(add_instruction=lambda text: None, add_words=lambda words: None)),
        cancel=asyncio.Event(),
        output_chars=4_000,
        facts=new_facts,
    )


async def test_a_left_question_notifies_the_user() -> None:
    notifications: list[tuple[str, str]] = []
    left: list[tuple[object, ...]] = []

    async def leave(*args: object, **kwargs: object) -> SimpleNamespace:
        left.append(args)
        return SimpleNamespace(status="left")

    async def notify(title: str, message: str) -> None:
        notifications.append((title, message))

    async def left_questions(thread_id: str) -> list[object]:
        return []

    runtime = SimpleNamespace(
        approvals=SimpleNamespace(leave=leave, answering=asyncio.Lock()),
        notify=notify,
        store=SimpleNamespace(left_questions=left_questions),
    )
    tool = next(tool for tool in build_meta_tools() if tool.spec.name == ASK_USER_TOOL)
    context = _context(runtime)
    prepared = await tool.prepare({"question": "Which port should I note?"}, context)

    result = await prepared.run(context)

    assert "left for the user" in result.text
    assert left
    assert notifications == [("Dot has a question", "Which port should I note?")]
    call = ToolCall(id="question", name=ASK_USER_TOOL, arguments={"question": "Which port should I note?"})
    facts = with_outcomes(new_facts(), (ToolOutcome(call=call, action=prepared.action, result=result, seconds=0),))
    evidence = render_facts(facts, (), ())
    assert "E1: ask_user Ask the user: Which port should I note?:" in evidence and "left for the user" in evidence


async def test_a_helpers_finish_leaves_the_owner_no_question() -> None:
    """Item 857: a helper asks the owner nothing; a finish of one that names questions is refused, and no card is left
    and no notice sent."""
    left: list[tuple[object, ...]] = []
    notifications: list[tuple[str, str]] = []

    async def leave(*args: object, **kwargs: object) -> SimpleNamespace:
        left.append(args)
        return SimpleNamespace(status="left")

    async def notify(title: str, message: str) -> None:
        notifications.append((title, message))

    async def get_run(run_id: str) -> SimpleNamespace:
        return SimpleNamespace(parent_run_id="run-parent")

    runtime = SimpleNamespace(
        approvals=SimpleNamespace(leave=leave), notify=notify, store=SimpleNamespace(get_run=get_run)
    )
    tool = next(tool for tool in build_meta_tools() if tool.spec.name == FINISH_TOOL)
    context = _context(runtime)
    prepared = await tool.prepare(
        {"answer": "Waits on a choice.", "success": False, "questions": [{"question": "Which domain?"}]}, context
    )

    result = await prepared.run(context)

    assert result.is_error and "helper asks the owner nothing" in result.text
    assert left == [] and notifications == []


@pytest.mark.parametrize("status", ["approved", "denied"])
async def test_only_a_question_that_got_an_answer_is_evidence_for_the_goal_check(status: str) -> None:
    async def left_questions(thread_id: str) -> list[object]:
        return []

    async def request(*args: object, **kwargs: object) -> ApprovalOutcome:
        if status == "approved":
            return ApprovalOutcome(approval_id="apr_1", status="approved", decided_by="owner", note="Blue")
        return ApprovalOutcome(approval_id="apr_1", status="denied", decided_by="review", note="Nobody was asked.")

    runtime = SimpleNamespace(
        approvals=SimpleNamespace(request=request, answering=asyncio.Lock()),
        store=SimpleNamespace(left_questions=left_questions),
    )
    tool = next(tool for tool in build_meta_tools() if tool.spec.name == ASK_USER_TOOL)
    context = _context(runtime, questions="wait")
    call = ToolCall(
        id="question", name=ASK_USER_TOOL, arguments={"question": "Red or blue?", "options": ["Red", "Blue"]}
    )
    prepared = await tool.prepare(call.arguments, context)
    result = await prepared.run(context)
    facts = with_outcomes(new_facts(), (ToolOutcome(call=call, action=prepared.action, result=result, seconds=0),))
    if status == "approved":
        assert record_ids(facts) == ("E1",)
        assert "E1: ask_user Ask the user: Red or blue?: The user chose “Blue”." in render_facts(facts, (), ())
    else:
        assert record_ids(facts) == ()


async def test_notify_tells_the_owner_where_they_are_not_only_on_the_mac() -> None:
    """Item 3132 (audit #1959 F20): Dot is phone-only, so a run's notify goes through tell_owner (the phone's push,
    the pages, the channels), opening this run, and not only as a macOS banner nobody is at the Mac to see."""
    banners: list[tuple[str, str]] = []
    told: list[tuple[object, ...]] = []

    async def notify(title: str, message: str) -> None:
        banners.append((title, message))

    async def emit(*args: object) -> None:
        told.append(args)

    runtime = SimpleNamespace(notify=notify, bus=SimpleNamespace(emit=emit))
    tool = next(tool for tool in build_meta_tools() if tool.spec.name == NOTIFY_TOOL)
    context = _context(runtime)
    prepared = await tool.prepare({"title": "Course", "message": "The booking needs you."}, context)

    result = await prepared.run(context)

    assert not result.is_error
    assert banners == []
    assert told == [
        (
            SYSTEM_RUN_ID,
            OWNER_TOLD_EVENT,
            {
                "title": "Course",
                "text": "The booking needs you.",
                "url": "#/runs/run-1",
                "kind": "system",
                "subject": "",
            },
            False,
        )
    ]
