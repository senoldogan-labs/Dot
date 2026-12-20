"""The queue-following decisions of item 3528: values in, the step the manager takes out."""

import pytest
from pydantic import JsonValue

from dotagent.agent.queue_follow import (
    after_failed_retry,
    another_end_waits,
    drain_blocked,
    end_waits_to_follow,
    failed_moves_queue,
    follow_queue_action,
    free_task_order,
    held_for_free_task,
    holds_for_free_task,
    late_message_text,
    several_chat_tasks,
    task_at_work,
)
from dotagent.store.endings import PREFIX_LIMIT, PREFIX_MODEL_REFUSED, RESULT_STOPPED
from dotagent.store.models import RunStatus


@pytest.mark.parametrize(
    ("status", "sent_now", "delegated", "leaves_queues", "action"),
    [
        # A delegated run, and a process that leaves the queues to the daemon, leave the queue alone.
        ("done", False, True, False, "leave"),
        ("failed", True, False, True, "leave"),
        # Stopped for a queued message sent now: it starts however the run ended, but for a done end.
        ("cancelled", True, False, False, "drain_sent_now"),
        ("failed", True, False, False, "drain_sent_now"),
        ("done", True, False, False, "drain_done"),
        # A failed end is tried once more first (item 3251); a done end drains; any other end holds.
        ("failed", False, False, False, "retry_failed"),
        ("done", False, False, False, "drain_done"),
        ("cancelled", False, False, False, "hold_if_queued"),
        ("blocked", False, False, False, "hold_if_queued"),
    ],
)
def test_follow_queue_action(
    status: RunStatus, sent_now: bool, delegated: bool, leaves_queues: bool, action: str
) -> None:
    assert follow_queue_action(status, sent_now, delegated, leaves_queues) == action


@pytest.mark.parametrize(
    ("retried", "moves_on", "action"),
    [
        (True, False, "retried"),
        (True, True, "retried"),
        (False, True, "drain_failed"),
        (False, False, "hold_if_queued"),
    ],
)
def test_after_failed_retry(retried: bool, moves_on: bool, action: str) -> None:
    assert after_failed_retry(retried, moves_on) == action


@pytest.mark.parametrize(
    ("result", "error", "moves"),
    [
        ("the file does not exist, so nothing was written", None, True),
        ("the file does not exist", {"kind": "provider"}, True),
        # A plan limit ends failed and is told by the error's kind alone (item 3129).
        ("the plan's limit", {"kind": "plan_limit"}, False),
        (f"{PREFIX_LIMIT} (61.2 of 60 minutes) and did not finish when it was told to.", None, False),
        (f"{PREFIX_MODEL_REFUSED} (ollama:m). Its words:\n\nI can't help with that.", None, False),
        (RESULT_STOPPED, {"kind": 7}, True),
        ("the file does not exist", "not an error object", True),
    ],
)
def test_failed_moves_queue(result: str, error: JsonValue, moves: bool) -> None:
    assert failed_moves_queue("failed", result, None, error) is moves


def test_failed_moves_queue_reads_the_stored_end_reason() -> None:
    assert failed_moves_queue("failed", "any words", "stalled", None) is False


@pytest.mark.parametrize(
    ("stopping", "claimed", "active", "ending", "end_waiting", "blocked"),
    [
        (False, False, False, False, False, False),
        (True, False, False, False, False, True),
        (False, True, False, False, False, True),
        (False, False, True, False, False, True),
        (False, False, False, True, False, True),
        (False, False, False, False, True, True),
    ],
)
def test_drain_blocked(
    stopping: bool, claimed: bool, active: bool, ending: bool, end_waiting: bool, blocked: bool
) -> None:
    assert drain_blocked(stopping, claimed, active, ending, end_waiting) is blocked


def test_ends_waiting_to_follow() -> None:
    ends = {"run-a": "chat", "run-b": "lane"}
    assert end_waits_to_follow("chat", ends) is True
    assert end_waits_to_follow("other", ends) is False
    assert end_waits_to_follow("chat", {}) is False
    # A drain past its own end's mark is not held by it; another waiting end of the chat holds it (item 3530).
    assert another_end_waits("chat", "run-a", ends) is False
    assert another_end_waits("chat", None, ends) is True
    assert another_end_waits("chat", "run-b", ends) is True
    assert another_end_waits("other", None, ends) is False


def test_free_task_decisions() -> None:
    assert several_chat_tasks(1) is False
    assert several_chat_tasks(2) is True
    assert holds_for_free_task(1, 2) is False
    assert holds_for_free_task(2, 2) is True
    assert held_for_free_task("tasks") is True
    assert held_for_free_task("owner") is False
    assert held_for_free_task("crash") is False
    assert held_for_free_task(None) is False
    assert free_task_order("chat", ["lane-a", "lane-b"]) == ("chat", "lane-a", "lane-b")
    assert task_at_work(None) is False
    assert task_at_work("running") is True
    assert task_at_work("ending") is True
    assert task_at_work("done") is False
    assert task_at_work("failed") is False


def test_late_message_text() -> None:
    assert late_message_text("parent-run", "the owner's words", "as sent") is None
    assert late_message_text(None, "the owner's words", "as sent") == "the owner's words"
    assert late_message_text(None, "", "as sent") == "as sent"
