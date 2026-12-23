"""The states of a question card and the moves out of open (item 2683, agent/question_cards.py)."""

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from structlog.testing import capture_logs
from structlog.typing import EventDict

from dotagent.agent.manager import RunManager
from dotagent.agent.question_cards import (
    ANSWER_NOTE_MAX_CHARS,
    ASK_USER_TOOL,
    CHAT_DECIDER,
    CLOSE_REASON_MAX_CHARS,
    FINISH_QUESTION_KEY,
    HOP_CARD_KEY,
    MID_RUN_KEY,
    TYPED_SOURCES,
    answerable_in_chat,
    answered_in_chat,
    answers_on_delivery,
    asked_before,
    asked_by_the_run,
    close_answered_cards,
    closed_by_agent,
    replaced,
    same_question,
    typed_by_the_owner,
)
from dotagent.core.types import JsonObject
from dotagent.server import CLI_SOURCE, REVIEW_SOURCE, UI_SOURCE, VOICE_SOURCE, routes_queue, routes_runs
from dotagent.server.context import ServerContext
from dotagent.server.routes_queue import _answered_task
from dotagent.server.views import QueueMessageRequest, SteerRequest
from dotagent.store.db import Store
from dotagent.store.models import ApprovalRecord, RunRecord, SentClaim, ThreadRecord


def test_the_card_keeps_the_message_that_answered_it_and_the_reason_it_was_closed() -> None:
    assert answered_in_chat("  blue, and make it bold \n").note == "blue, and make it bold"
    assert closed_by_agent(" found it in the README ").note == "found it in the README"
    assert replaced().note == ""


def test_a_long_message_or_reason_is_cut_with_an_ellipsis() -> None:
    note: str = answered_in_chat("a" * (ANSWER_NOTE_MAX_CHARS + 50)).note
    assert len(note) == ANSWER_NOTE_MAX_CHARS and note.endswith("…")
    reason: str = closed_by_agent("b" * (CLOSE_REASON_MAX_CHARS + 1)).note
    assert len(reason) == CLOSE_REASON_MAX_CHARS and reason.endswith("…")


def test_the_same_question_asked_again_matches_whatever_its_case_spaces_and_end_mark() -> None:
    assert same_question("Which colour should the buttons be?", "which colour  should the buttons be")
    assert same_question("Which colour?", "Which colour?\n")
    assert not same_question("Which colour should the buttons be?", "Which colour should the links be?")


@pytest.mark.parametrize(
    ("target", "answered"),
    [
        ("que_mxa_1a2b3c", None),
        ("steered:run_mxa_1a2b3c", "thr_chat"),
        ("run_mxa_1a2b3c", None),
        ('routed:{"kind":"queued","thread_id":"thr_lane","run_id":null,"message_id":"que_1"}', None),
        ('routed:{"kind":"steered","thread_id":"thr_lane","run_id":"run_1","message_id":null}', "thr_lane"),
        ('routed:{"kind":"continued","thread_id":"thr_lane","run_id":"run_1","message_id":null}', "thr_lane"),
        ('routed:{"kind":"new","thread_id":"thr_new","run_id":"run_1","message_id":null}', None),
        ('routed:{"kind":"stopped","thread_id":"thr_chat","run_id":"run_1","message_id":null}', None),
    ],
)
def test_a_message_answers_a_task_at_once_only_when_it_is_delivered_to_its_run(
    target: str, answered: str | None
) -> None:
    """Steered where it was sent, or routed to a task and steered or continued there, it answers that task's cards at
    once (item 2683); one left in a queue answers nothing until it reaches a run (item 2697), and a request that
    started in a chat of its own, a new task or a stop answers none."""
    assert _answered_task(target, "thr_chat") == answered


def _left(marks: JsonObject, created_at: float) -> ApprovalRecord:
    return ApprovalRecord(
        id="apr-1",
        run_id="run-1",
        created_at=created_at,
        decided_at=None,
        status="left",
        tool=ASK_USER_TOOL,
        summary="Which colour?",
        severity="question",
        args={"question": "Which colour?", **marks},
        decided_by=None,
        note="",
        digest=None,
        kept_until=None,
        permit_until=None,
        used_at=None,
        scope_thread_id=None,
    )


def test_only_the_runs_own_questions_are_its_to_close_and_a_written_message_answers_those_asked_while_it_worked() -> (
    None
):
    asked: ApprovalRecord = _left({MID_RUN_KEY: True}, 1.0)
    at_the_end: ApprovalRecord = _left({FINISH_QUESTION_KEY: True}, 1.0)
    hop: ApprovalRecord = _left({HOP_CARD_KEY: 5}, 1.0)
    unmarked: ApprovalRecord = _left({}, 1.0)
    assert [asked_by_the_run(card) for card in (asked, at_the_end, hop, unmarked)] == [True, True, False, False]
    assert [answerable_in_chat(card) for card in (asked, at_the_end, hop, unmarked)] == [True, False, False, False]
    # A hop card that somehow carried a run's mark is still the daemon's.
    assert not asked_by_the_run(_left({HOP_CARD_KEY: 5, MID_RUN_KEY: True}, 1.0))
    assert not asked_by_the_run(asked.model_copy(update={"status": "approved"}))


def test_a_message_answers_only_the_cards_asked_by_the_time_it_came_in() -> None:
    assert asked_before(_left({MID_RUN_KEY: True}, 10.0), 10.0)
    assert not asked_before(_left({MID_RUN_KEY: True}, 10.5), 10.0)


def test_only_a_source_a_person_typed_closes_a_card() -> None:
    """Item 2697: the pages' and the phone's message (both ``ui``) and ``dotx run``'s are typed; a code review's
    own run, a spoken request, a schedule's, a watcher's or a helper's is not."""
    assert frozenset({UI_SOURCE, CLI_SOURCE}) == TYPED_SOURCES
    assert typed_by_the_owner(UI_SOURCE) and typed_by_the_owner(CLI_SOURCE)
    assert not any(
        typed_by_the_owner(source) for source in (REVIEW_SOURCE, VOICE_SOURCE, "schedule", "watcher", "delegate", "")
    )


def test_a_queued_message_answers_cards_only_as_the_owners_typed_words() -> None:
    """Item 2697: a press's answer (``answers``), a reaction's follow-up, a spoken request and a run of Dot's own are
    no typed message, and answer no card when delivered."""
    assert answers_on_delivery(SimpleNamespace(answers=None, follow_up=None, source=UI_SOURCE))
    assert answers_on_delivery(SimpleNamespace(answers=None, follow_up=None, source=CLI_SOURCE))
    assert not answers_on_delivery(SimpleNamespace(answers="apr-1", follow_up=None, source=UI_SOURCE))
    assert not answers_on_delivery(SimpleNamespace(answers=None, follow_up=object(), source=UI_SOURCE))
    assert not answers_on_delivery(SimpleNamespace(answers=None, follow_up=None, source=REVIEW_SOURCE))
    assert not answers_on_delivery(SimpleNamespace(answers=None, follow_up=None, source=VOICE_SOURCE))


async def test_a_typed_message_closes_the_cards_after_it_was_sent_and_a_reviews_does_not() -> None:
    """Item 2697: the pages' typed message answers its chat's cards; a code review's own run, whose goal is the diff,
    and a spoken request close none."""
    answered: list[tuple[str, str, float]] = []

    class Manager:
        async def answered_in_chat(self, thread_id: str, text: str, sent_at: float) -> None:
            answered.append((thread_id, text, sent_at))

    await close_answered_cards(Manager(), "thr_1", "Blue", 10.0, UI_SOURCE)
    await close_answered_cards(Manager(), "thr_1", "the diff", 10.0, REVIEW_SOURCE)
    await close_answered_cards(Manager(), "thr_1", "spoken", 10.0, VOICE_SOURCE)
    await close_answered_cards(Manager(), None, "Blue", 10.0, UI_SOURCE)
    assert answered == [("thr_1", "Blue", 10.0)]


async def test_a_card_that_cannot_be_closed_is_logged_and_fails_no_send() -> None:
    """Item 2697: a store that cannot write the card logs a warning with fields and never fails the sending, whose key
    must stand so that a retry does not send the message twice."""

    class Manager:
        async def answered_in_chat(self, thread_id: str, text: str, sent_at: float) -> None:
            raise OSError("database unavailable")

    with capture_logs() as logs:
        await close_answered_cards(Manager(), "thr_1", "Blue", 10.0, UI_SOURCE)

    warnings: list[EventDict] = [entry for entry in logs if entry["event"] == "answered_in_chat_failed"]
    assert len(warnings) == 1
    warning: EventDict = warnings[0]
    assert warning["log_level"] == "warning"
    assert warning["thread_id"] == "thr_1"
    assert warning["sent_at"] == 10.0
    assert warning["text_chars"] == 4
    assert warning["error_class"] == "OSError"
    assert warning["error_message"] == "database unavailable"


async def test_a_typed_answer_resolves_the_pending_question_a_run_waits_on(tmp_path: Path) -> None:
    """Item 3048: a ``pending`` mid-run question is answerable in the chat, and resolving it is what wakes the
    waiting run; a pending card of another tool is not a question and stays alone."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread: ThreadRecord = await store.create_thread("Port", UI_SOURCE)
        run: RunRecord = await store.create_run(
            thread.id,
            "Note the port.",
            "task",
            "ollama:x",
            None,
            UI_SOURCE,
            "medium",
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
        card: ApprovalRecord = await store.create_approval(
            run.id,
            ASK_USER_TOOL,
            "Which port?",
            "question",
            {"question": "Which port?", "options": [], "multiple": False, MID_RUN_KEY: True},
        )
        other: ApprovalRecord = await store.create_approval(run.id, "shell", "Run it?", "high", {})
        assert answerable_in_chat(card)
        assert not answerable_in_chat(other)
        resolve = AsyncMock()
        manager = SimpleNamespace(
            _answering=asyncio.Lock(),
            _runtime=SimpleNamespace(store=store, approvals=SimpleNamespace(resolve=resolve, end_card=AsyncMock())),
        )
        await RunManager.answered_in_chat(cast(RunManager, manager), thread.id, "8431", time.time() + 1)
        resolve.assert_awaited_once_with(card.id, True, CHAT_DECIDER, "8431", None)
    finally:
        await store.close()


async def test_a_message_sent_again_closes_the_cards_its_first_sending_left_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3996: a steer, or a message steered where it was sent, whose first sending placed it and then failed
    before its cards closed is sent again to the settled receipt, which closes them as of the first sending; one
    left in a queue still answers nothing."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread: ThreadRecord = await store.create_thread("Colour", UI_SOURCE)
        run: RunRecord = await store.create_run(
            thread.id,
            "Colour it.",
            "task",
            "ollama:x",
            None,
            UI_SOURCE,
            "medium",
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
        answered: list[tuple[str, str, float]] = []

        class Manager:
            async def answered_in_chat(self, thread_id: str, text: str, sent_at: float) -> None:
                answered.append((thread_id, text, sent_at))

        ctx: ServerContext = cast(
            ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store), manager=Manager())
        )
        monkeypatch.setattr(routes_runs, "run_detail", AsyncMock(return_value=None))
        monkeypatch.setattr(routes_queue, "queue_receipt", AsyncMock(return_value=None))
        first_sent: float = time.time() - 60.0

        async def settled(key: str, target: str) -> None:
            assert await store.claim_sent(key, first_sent, first_sent - 120.0, first_sent - 86_400.0) is None
            await store.settle_sent(SentClaim(key=key, sent_at=first_sent), target)

        await settled("steer:steer-cards-000001", run.id)
        await routes_runs._steer_run(ctx, run.id, SteerRequest(text="Blue", key="steer-cards-000001"))
        await settled("queue:queue-cards-000001", f"steered:{run.id}")
        await routes_queue._place_message(
            ctx, thread.id, QueueMessageRequest(text="Green", key="queue-cards-000001", steer=True)
        )
        # The bare run id a sending that failed before it was settled leaves.
        await settled("queue:queue-cards-000003", run.id)
        await routes_queue._place_message(
            ctx, thread.id, QueueMessageRequest(text="Red", key="queue-cards-000003", steer=True)
        )
        await settled("queue:queue-cards-000002", "que_waiting")
        await routes_queue._place_message(ctx, thread.id, QueueMessageRequest(text="Later", key="queue-cards-000002"))
        assert answered == [(thread.id, text, first_sent) for text in ("Blue", "Green", "Red")]
    finally:
        await store.close()
