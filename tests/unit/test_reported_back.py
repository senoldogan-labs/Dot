"""The fields a helper's late report carries on its ``steer`` event (item 2899): the report's own words and its author,
so that no page reads the note's words to the model."""

from pathlib import Path

from dotagent.agent.attachments import UserInput, steer_event
from dotagent.agent.helper_reports import DetachedHelper, in_group_chat, late_report_note
from dotagent.agent.reported_back import NO_REPORT_WORDS, ReportedBack, report_words
from dotagent.store.db import Store
from dotagent.store.models import AgentRecord, RunRecord
from dotagent.tools.context import DelegateOutcome


def _agent() -> AgentRecord:
    return AgentRecord(
        id="agt_radar",
        name="X Radar",
        role="Watches X",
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


def _run(result: str) -> RunRecord:
    return RunRecord(
        id="run_radar",
        thread_id="thread_radar",
        goal="Watch X",
        mode="task",
        model="ollama:scripted",
        status="done",
        created_at=1.0,
        finished_at=2.0,
        result=result,
        steps=12,
        input_tokens=0,
        output_tokens=0,
        parent_run_id="run_lead",
        source="team",
        effort=None,
        speed="standard",
        once=None,
        approvals="yolo",
        goal_mode=False,
        agent_id="agt_radar",
        rewindable=False,
    )


def _note(reported: ReportedBack | None, text: str = "[system note] x") -> UserInput:
    return UserInput(
        text=text,
        files=(),
        question_id=None,
        vouches=False,
        said="",
        reaction="note",
        of_dot=True,
        helper_run_id="run_radar",
        reported=reported,
    )


def test_a_late_replys_event_carries_the_report_and_its_author_beside_the_note() -> None:
    reported = ReportedBack(report="@Dot: three accounts moved.", agent_id="agt_radar", agent_name="X Radar")
    event = steer_event(_note(reported), tainted=False)
    assert event["source"] == "helper_report" and event["helper_run_id"] == "run_radar"
    assert event["report"] == "@Dot: three accounts moved."
    assert (event["agent_id"], event["agent_name"]) == ("agt_radar", "X Radar")
    assert event["of_dot"] is True


def test_a_helper_that_is_no_bots_has_the_report_and_no_author() -> None:
    event = steer_event(_note(ReportedBack(report="Found 12.", agent_id=None, agent_name=None)), tainted=False)
    assert event["report"] == "Found 12." and event["agent_id"] is None and event["agent_name"] is None


def test_a_note_without_the_fields_is_the_event_it_was() -> None:
    event = steer_event(_note(None), tainted=False)
    assert "report" not in event and "agent_name" not in event and event["source"] == "helper_report"


def test_the_report_is_the_helpers_result_trimmed_and_never_the_notes_words() -> None:
    assert report_words("  Done.\n") == "Done."
    assert report_words("   ") == NO_REPORT_WORDS
    outcome = DelegateOutcome(run=_run("@Dot: done."), tainted=True)
    entry = DetachedHelper(helper_run_id="run_radar", parent_run_id="run_lead", thread_id="t", step=None, since=1.0)
    note = late_report_note(outcome, entry, _agent())
    # The note is for the model: it holds what the fields leave out.
    assert "[system note]" in note and "<agent_reply nonce=" in note and "run_radar" in note
    assert "[system note]" not in report_words(outcome.run.result)


async def test_a_member_of_a_group_chat_is_told_by_its_chat_and_nowhere_else(tmp_path: Path) -> None:
    """Item 2912: a late reply is a member's own message only in a group chat of a team the agent is in; in another
    chat, in a chat with no team and for an agent that is not in the team, it stays a folded report."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        radar = await store.create_agent("X Radar", "", "", None, None, (), None, None)
        stranger = await store.create_agent("Stranger", "", "", None, None, (), None, None)
        team = await store.create_team("X Growth Team", "", [radar.id], None)
        group = await store.create_thread("X Growth Team", "ui", team.id)
        plain = await store.create_thread("A chat", "ui")
        assert await in_group_chat(store, group.id, radar.id)
        assert not await in_group_chat(store, group.id, stranger.id)
        assert not await in_group_chat(store, plain.id, radar.id)
    finally:
        await store.close()
