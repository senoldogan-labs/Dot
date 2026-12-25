"""The pure part of a group chat's fan-out (item 2893): what the lead's call reads back when it did not wait, what a
late reply's note says of who still works, and how a run started for several replies at once reads them."""

from dotagent.agent.helper_reports import DetachedHelper, late_report_note, still_working_line
from dotagent.llm.types import user_message
from dotagent.store.models import AgentRecord, RunRecord
from dotagent.tools.base import ToolResult
from dotagent.tools.context import DelegateOutcome
from dotagent.tools.team import group_conversation, late_reply_opening, render_released


def _agent(name: str) -> AgentRecord:
    return AgentRecord(
        id=f"agt_{name}",
        name=name,
        role=f"The {name}",
        instructions="",
        effort=None,
        approvals=None,
        tools=(),
        created_at=1.0,
        updated_at=1.0,
        made_by=None,
        look=None,
        paused_at=None,
    )


def _run(name: str) -> RunRecord:
    return RunRecord(
        id=f"run_{name}",
        thread_id=f"thread_{name}",
        goal="Do the part",
        mode="task",
        model="ollama:scripted",
        status="done",
        created_at=1.0,
        finished_at=2.0,
        result=f"{name} is done.",
        steps=2,
        input_tokens=0,
        output_tokens=0,
        parent_run_id="run_lead",
        source="team",
        effort=None,
        speed="standard",
        once=None,
        approvals="yolo",
        goal_mode=False,
        agent_id=f"agt_{name}",
        rewindable=False,
    )


def _entry(name: str) -> DetachedHelper:
    return DetachedHelper(
        helper_run_id=f"run_{name}", parent_run_id="run_lead", thread_id="thread_chat", step=None, since=1.0
    )


def test_a_call_that_did_not_wait_says_the_agent_works_beside_the_others_and_that_its_reply_comes_as_a_note() -> None:
    outcome: DelegateOutcome = DelegateOutcome(run=_run("Scout"), tainted=False, detached=True, asked_no_wait=True)
    result: ToolResult = render_released(_agent("Scout"), outcome)
    assert not result.is_error and not result.untrusted
    assert "Scout (run run_Scout) started on its part and works at the same time as the other agents." in result.text
    assert "note from Dot that names Scout" in result.text and "do not poll" in result.text
    assert "The owner wrote" not in result.text
    # A wait the owner's message ended says that, and nothing of starting at once.
    ended: DelegateOutcome = DelegateOutcome(run=_run("Scout"), tainted=False, detached=True)
    assert "The owner wrote to you while you waited" in render_released(_agent("Scout"), ended).text


def test_a_late_reply_says_who_still_works_or_that_none_does_for_an_agent_and_nothing_for_a_helper() -> None:
    outcome: DelegateOutcome = DelegateOutcome(run=_run("Scout"), tainted=False)
    busy: str = late_report_note(outcome, _entry("Scout"), _agent("Scout"), ["Writer", "Editor"])
    assert busy.endswith(still_working_line(["Writer", "Editor"]))
    assert "Still working in this chat: Writer, Editor." in busy and "Do not write your final message" in busy
    free: str = late_report_note(outcome, _entry("Scout"), _agent("Scout"), [])
    assert free.endswith(
        "No other agent works in this chat now: put the answers together and end with your one message to the owner."
    )
    # Without the list (a reply read where it is not known) and for a plain helper the note is as it was.
    assert "works in this chat" not in late_report_note(outcome, _entry("Scout"), _agent("Scout"))
    assert "works in this chat" not in late_report_note(outcome, _entry("Scout"), None, ["Writer"])


def test_a_run_started_for_several_replies_reads_each_under_its_agents_name() -> None:
    """Fan-out ends agents together, and their reports reach the lead in one message: a later agent's words were read
    as the first one's."""
    notes: list[str] = []
    for name in ("Scout", "Writer"):
        notes.append(
            f"{late_reply_opening(_agent(name))} Its report reached you as this note, not as the result of a call, "
            f"so no plan step was marked by it.\n{name} (run run_{name}) ended as done after 3 steps.\n"
            f"{name} found it.\n{still_working_line([])}"
        )
    said: str = group_conversation([user_message("\n\n".join(notes), ())], "Dot")
    assert said.startswith("Scout: Scout found it.")
    assert "\n\nWriter: Writer found it." in said
    assert "Scout: Scout found it.\nNo other agent" in said and said.count("Scout:") == 1
