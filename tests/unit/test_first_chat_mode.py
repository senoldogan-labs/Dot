"""The mode a chat keeps from its first run (item 2881): a message sent on Auto leaves the chat on Auto, whatever its
words settled; a mode the owner named, or a run that says nothing of what it asked, keeps the run's own."""

import pytest

from dotagent.agent.chat_choices import CHAT_APPROVALS, approvals_since, first_chat_mode
from dotagent.agent.mode_words import resolve_mode_with_reason
from dotagent.core.types import JsonObject
from dotagent.policy.types import ApprovalMode
from dotagent.store.models import ChatChoices, ChatMode, EventRecord, RunMode


@pytest.mark.parametrize(
    ("words", "settled"),
    [
        ("Fix the failing tests.", "task"),
        ("What is two plus two?", "task"),
        ("Don't change anything, just find the bug.", "research"),
        ("Salt okunur kal, özetle.", "research"),
    ],
)
def test_a_chat_started_on_auto_stays_on_auto_whatever_its_words_settled(words: str, settled: RunMode) -> None:
    mode, audit = resolve_mode_with_reason("auto", words)
    assert mode == settled
    assert first_chat_mode(mode, audit) == "auto"


@pytest.mark.parametrize("named", ["task", "chat", "research"])
def test_a_mode_the_owner_named_is_the_chats(named: ChatMode) -> None:
    mode, audit = resolve_mode_with_reason(named, "Just research the market.")
    assert first_chat_mode(mode, audit) == named


def test_a_run_that_says_nothing_of_what_it_asked_keeps_its_own_mode() -> None:
    assert first_chat_mode("research", None) == "research"
    assert first_chat_mode("task", None) == "task"


@pytest.mark.parametrize(
    ("said", "keeps", "since"),
    [
        ({CHAT_APPROVALS: "yolo"}, "ask", "ask"),
        ({CHAT_APPROVALS: "ask"}, "ask", None),
        # Runs from before item 4209 say what their own thread kept; a task's thread keeps what it kept.
        ({"chat_approvals": "yolo"}, "ask", "ask"),
        ({"chat_approvals": None}, "ask", "ask"),
        ({"chat_approvals": None}, None, None),
        ({"chat_approvals": "yolo"}, "yolo", None),
        ({}, "ask", None),
    ],
)
def test_a_run_takes_its_chats_approvals_only_where_they_changed_since(
    said: JsonObject, keeps: ApprovalMode | None, since: ApprovalMode | None
) -> None:
    """Item 4209: a run in yolo asks nothing new once it goes on in a chat nobody has changed. The chat asks now."""
    started = EventRecord(id=1, run_id="run", ts=0.0, kind="run_queued", data=said)
    own = ChatChoices(mode="task", model=None, effort=None, approvals=keeps, goal_mode=False)
    assert approvals_since(started, own, "ask") == since
