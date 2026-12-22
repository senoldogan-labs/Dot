"""The life of a question card (item 2683): a question ``ask_user`` (or a ``finish``) left on the chat, from open to how
it ended. The card is an approval record (``ApprovalStatus``); how a card that is no longer open ended is read from its
status and who decided it, so the states live here, in one place, and the page mirrors them
(``static/js/cardstate.js``):

- ``open``: it waits for the owner (``pending`` or ``left``);
- ``answered``: the owner tapped an option or wrote an answer on the card, or wrote in the chat instead of pressing it
  (``approved``, :data:`CHAT_DECIDER`, the words they wrote as its note); a message still in the chat's queue answers
  it only once it reaches a run (item 2697);
- ``skipped``: the owner dismissed it (``denied``);
- ``replaced``: the run asked the same question again, and the new card is the one to answer (``expired``,
  :data:`REPLACED_DECIDER`);
- ``closed``: the run closed it itself, as it no longer needs an answer (``expired``, :data:`AGENT_DECIDER`, the run's
  reason as its note);
- ``expired``: anything else that ended it unanswered: its chat rewound to before it, its time run out.

Each move away from ``open`` is a :class:`CardEnd`, made by one function here; the broker stores it
(``ApprovalBroker.end_card``), and only on a card that is still open. A message typed in the chat closes the cards it
answers through :func:`close_answered_cards`, best effort, and only for a source a person typed (item 2697)."""

import re
from typing import Literal, Protocol

from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.server import CLI_SOURCE, UI_SOURCE
from dotagent.store.models import ApprovalRecord, QueuedMessage, RunRecord

# The tool whose cards are questions to the owner: the run's own (``ask_user``, a ``finish``'s questions), and cards the
# daemon leaves under its name, such as the hop limit's (item 1741), which are no question of the run's.
ASK_USER_TOOL: str = "ask_user"
# The marks in a card's args of the questions the run asked itself: one ``ask_user`` put while the run works (item
# 2457), which the chat draws as a card in the conversation, answered with a tap, whose dismissal tells the run to pick
# itself; and one a ``finish`` left as it ends (item 2130). Only these are the run's to close or to ask again.
MID_RUN_KEY: str = "mid_run"
FINISH_QUESTION_KEY: str = "finish_question"
# The mark of the hop limit's card (item 1741): the owner's leave for a chain of agents to go on, never the run's.
HOP_CARD_KEY: str = "hop_limit"
# Who decided a card that ended without a press on it.
CHAT_DECIDER: str = "chat"
REPLACED_DECIDER: str = "replaced"
AGENT_DECIDER: str = "agent"
# The sources of a message the owner typed in a chat (item 2697): the pages' and the phone's, which both send
# ``ui``, and ``dotx run``'s ``cli``. A code review's own run (``review``), a schedule's, a watcher's, a helper's and a
# spoken request (``voice``): none is the owner writing an answer, so none closes a card.
TYPED_SOURCES: frozenset[str] = frozenset({UI_SOURCE, CLI_SOURCE})
# What a card keeps of the message that answered it, and of the reason the run closed it: the message itself stands in
# the chat, and the reason is a line on the card.
ANSWER_NOTE_MAX_CHARS: int = 2000
CLOSE_REASON_MAX_CHARS: int = 200
_SPACES: re.Pattern[str] = re.compile(r"\s+")
# The marks a question may end with or not and still be the same question.
_END_MARKS: str = "?？.!…:;"

log = get_logger(__name__)


class CardEnd(FrozenModel):
    """How an open card ends: the status, who decided and the note the approval record keeps."""

    status: Literal["approved", "expired"]
    decided_by: str
    note: str


def is_open(card: ApprovalRecord) -> bool:
    """Whether ``card`` is an open question card left on its chat: ``left`` and no step kept for the owner (item 482,
    which has a time of its own and is not a question)."""
    return card.status == "left" and card.kept_until is None


def _legacy_finish_question(card: ApprovalRecord) -> bool:
    """The exact row shape that finish wrote before item 2683 added its marker."""
    return (
        card.severity == "question"
        and card.args.keys() == {"question", "options", "multiple"}
        and card.args["question"] == card.summary
        and isinstance(card.args["options"], list)
        and isinstance(card.args["multiple"], bool)
    )


def asked_by_the_run(card: ApprovalRecord) -> bool:
    """Whether ``card`` is an open question its run asked itself, with ``ask_user`` while it worked or in its
    ``finish``: the cards a run may close (``close_question``) or replace by asking again. Recognize their marks
    and the distinct shape of an older finish card. The daemon's hop-limit card is never the run's."""
    return (
        is_open(card)
        and card.tool == ASK_USER_TOOL
        and card.args.get(HOP_CARD_KEY) is None
        and (
            card.args.get(MID_RUN_KEY) is True
            or card.args.get(FINISH_QUESTION_KEY) is True
            or _legacy_finish_question(card)
        )
    )


def answerable_in_chat(card: ApprovalRecord) -> bool:
    """Whether a message written in the chat answers ``card``: a question its run asked while it worked, which
    says "Or answer in the chat below", whether the run went on without it (``left``) or waits on it
    (``pending``, item 3048). A ``finish``'s questions have an answer each in the panel, and a card of another
    tool is no question."""
    return (
        card.status in ("pending", "left")
        and card.kept_until is None
        and card.tool == ASK_USER_TOOL
        and card.args.get(HOP_CARD_KEY) is None
        and card.args.get(MID_RUN_KEY) is True
    )


def asked_before(card: ApprovalRecord, moment: float) -> bool:
    """Whether ``card`` was asked by ``moment``: a message answers only the cards open when it was sent, not one its
    run asked after reading it."""
    return card.created_at <= moment


def typed_by_the_owner(source: str) -> bool:
    """Whether ``source`` is a message a person typed in the chat (:data:`TYPED_SOURCES`): the pages', the phone's or
    ``dotx run``'s, never a run of Dot's own or a spoken request (item 2697)."""
    return source in TYPED_SOURCES


def answers_on_delivery(message: QueuedMessage) -> bool:
    """Whether ``message``, delivered from a chat's queue to its run, answers that chat's open cards (item 2697): the
    owner's typed words, not the answer a press on a card made (``answers``), a reaction's follow-up, a spoken request
    or a run of Dot's own."""
    return typed_by_the_owner(message.source) and message.answers is None and message.follow_up is None


def goes_on_from(run: RunRecord, earlier: RunRecord) -> bool:
    """Whether ``run`` goes on with the task of ``earlier`` in its chat (item 868): a resume of it, the run the answer
    to a question it left started (:meth:`RunManager._carry_on`), or the one the owner's answer to a step it kept
    started (:meth:`RunManager._carry_kept`). Each carries the goal of the run it goes on from, alone or followed by
    what was answered, as its own; a message the owner writes in the chat is a goal of its own."""
    return run.thread_id == earlier.thread_id and (
        run.goal == earlier.goal or run.goal.startswith(f"{earlier.goal}\n\n")
    )


class TaskCards(Protocol):
    """What the open questions of a task are read from."""

    async def left_questions(self, thread_id: str) -> list[ApprovalRecord]: ...

    async def get_run(self, run_id: str) -> RunRecord: ...


async def open_questions_of_task(store: TaskCards, run: RunRecord) -> list[ApprovalRecord]:
    """The questions still open on the chat of ``run`` that its task asked (item 2720): those ``run`` left, and those
    of the runs it goes on from (:func:`goes_on_from`), as when the answer to one of several questions started it and
    the others wait. A question of another task of the chat, or one the owner's message of its own left behind, is not
    this run's to wait on."""
    return [
        card
        for card in await store.left_questions(run.thread_id)
        if (card.tool == ASK_USER_TOOL or card.severity == "question")
        and goes_on_from(run, await store.get_run(card.run_id))
    ]


def _clipped(text: str, most: int) -> str:
    stripped: str = text.strip()
    return stripped if len(stripped) <= most else f"{stripped[: most - 1].rstrip()}…"


def answered_in_chat(text: str) -> CardEnd:
    """The end of an open card the owner answered by writing ``text`` in the chat instead of pressing it."""
    return CardEnd(status="approved", decided_by=CHAT_DECIDER, note=_clipped(text, ANSWER_NOTE_MAX_CHARS))


class CardAnswering(Protocol):
    """What a sent message asks of the runs: the one move that closes the cards it answered."""

    async def answered_in_chat(self, thread_id: str, text: str, sent_at: float) -> None: ...


async def close_answered_cards(
    manager: CardAnswering, thread_id: str | None, text: str, sent_at: float, source: str
) -> None:
    """Close as answered the cards the owner's typed message ``text`` answers (item 2683), once the message was sent.

    Nothing for a message no person typed (item 2697): a code review's own run, a schedule's, a watcher's or a spoken
    request answers no card. A failure here (a store that cannot write the card) is logged and never fails the send,
    whose idempotency key must stand, so that a retry does not send the message twice (item 2697)."""
    if thread_id is None or not typed_by_the_owner(source):
        return
    try:
        await manager.answered_in_chat(thread_id, text, sent_at)
    except Exception as error:  # noqa: BLE001 - the send already happened; its key must stand (see the docstring).
        log.warning(
            "answered_in_chat_failed",
            thread_id=thread_id,
            sent_at=sent_at,
            text_chars=len(text),
            error_class=type(error).__name__,
            error_message=str(error),
        )


def replaced() -> CardEnd:
    """The end of an open card whose question the run asked again: the new card is the one to answer."""
    return CardEnd(status="expired", decided_by=REPLACED_DECIDER, note="")


def closed_by_agent(reason: str) -> CardEnd:
    """The end of an open card the run closed itself, for ``reason``."""
    return CardEnd(status="expired", decided_by=AGENT_DECIDER, note=_clipped(reason, CLOSE_REASON_MAX_CHARS))


def question_key(text: str) -> str:
    """A question's words as two askings of it are compared: case, runs of white space and the marks it ends with
    do not count."""
    return _SPACES.sub(" ", text).strip().rstrip(_END_MARKS).strip().casefold()


def same_question(asked: str, other: str) -> bool:
    """Whether ``asked`` and ``other`` are the same question (:func:`question_key`)."""
    return question_key(asked) == question_key(other)
