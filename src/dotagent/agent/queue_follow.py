"""The queue-following decisions of the run manager, as pure functions (item 3528).

When a run ends, its chat's queue is drained, held for the owner, or left alone; a chat with several tasks
holds a task's queue until one frees, and a message that reached a run too late is queued or dropped. Those
choices are made here from values alone, so they are unit-tested without a store; :class:`RunManager
<dotagent.agent.manager.RunManager>` keeps the reads, the writes and the telling, and asks here between them.
The order of its reads is part of the behaviour (items 3129, 3454, 3458): a decision that needs a value the
manager has not read yet is a step of its own, never a reason to read early.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue

from dotagent.config import ResumeMode
from dotagent.core.errors import DotError, RestartingError
from dotagent.server import APP_MESSAGE_SOURCES
from dotagent.store.endings import classify_ending, queue_moves_on
from dotagent.store.models import WORKING_STATUSES, RunStatus

# What following a run's end does with its chat's queue, before any value only the store holds is read:
# ``leave`` (a delegated run, or a process that leaves the queues to the daemon), ``drain_sent_now`` (stopped
# for a queued message sent now), ``retry_failed`` (a failed end a try may help, item 3251), ``drain_done``,
# or ``hold_if_queued`` (an end that waits for the owner).
type FollowAction = Literal["leave", "drain_sent_now", "retry_failed", "drain_done", "hold_if_queued"]

# What a failed end does once the retry of item 3251 has had its try: ``retried`` (the queue moves on as that
# run ends), ``drain_failed`` (item 3129), or ``hold_if_queued``.
type FailedFollowAction = Literal["retried", "drain_failed", "hold_if_queued"]


type ClaimWrite = Literal["drop", "release", "hold"]


@dataclass(frozen=True)
class ClaimEnd:
    """The one store write for a started claim and what its caller does afterward."""

    write: ClaimWrite
    handling: Literal["handled", "reraise"] = "handled"
    notice: DotError | None = None


def claim_end(error: Exception | None) -> ClaimEnd:
    """A started run consumes its message. A restart releases it; other failures keep it held."""
    if error is None:
        return ClaimEnd("drop")
    if isinstance(error, RestartingError):
        return ClaimEnd("release")
    if isinstance(error, DotError):
        return ClaimEnd("hold", notice=error)
    return ClaimEnd("hold", handling="reraise")


def transient_retry_enabled(stopping: bool, mode: ResumeMode, source: str) -> bool:
    """Whether to read retry evidence at all; the evidence rule is still in the resume policy."""
    return not stopping and mode == "safe" and source in APP_MESSAGE_SOURCES


def transient_retry_kind(error: JsonValue) -> Literal["passing"] | None:
    """Only a passing provider error qualifies, as recorded on the original end event."""
    return "passing" if isinstance(error, dict) and error.get("kind") == "passing" else None


def follow_queue_action(status: RunStatus, sent_now: bool, delegated: bool, leaves_queues: bool) -> FollowAction:
    """The first step of following a run that ended ``status``: a delegated run and a process that leaves the
    queues to the daemon leave the queue alone, whatever else is true; a run stopped for a queued message
    sent now starts that message however it ended, but for a done end, which drains as any done end does; a
    failed end is tried once more first (item 3251); any other end holds the queue for the owner."""
    if delegated or leaves_queues:
        return "leave"
    if sent_now and status != "done":
        return "drain_sent_now"
    if status == "failed":
        return "retry_failed"
    if status == "done":
        return "drain_done"
    return "hold_if_queued"


def after_failed_retry(retried: bool, moves_on: bool) -> FailedFollowAction:
    """What a failed end does after its retry: one that started leaves the queue to that run's end, and
    ``moves_on`` (item 3129, :func:`failed_moves_queue`) is not read for it; else the queue drains or holds."""
    if retried:
        return "retried"
    return "drain_failed" if moves_on else "hold_if_queued"


def failed_moves_queue(status: RunStatus, result: str, end_reason: str | None, error: JsonValue) -> bool:
    """Whether a failed run, as stored, starts its chat's next queued message (item 3129): its ending, and
    the kind of the error its ``run_finished`` event holds (``error``), which alone tells a plan limit."""
    kind: JsonValue = error.get("kind") if isinstance(error, dict) else None
    return queue_moves_on(classify_ending(status, result, end_reason), kind if isinstance(kind, str) else None)


def end_waits_to_follow(thread_id: str, ends_to_follow: Mapping[str, str]) -> bool:
    """Whether an end of ``thread_id`` is recorded but not followed yet (``ends_to_follow`` maps such a run to
    its thread): that end decides its queue first (items 3454, 3530), so a freeing that finds one, whenever in
    its reads it looks, lets nothing go for the thread."""
    return thread_id in ends_to_follow.values()


def another_end_waits(thread_id: str, following: str | None, ends_to_follow: Mapping[str, str]) -> bool:
    """Whether an end of ``thread_id`` waits to be followed other than ``following`` itself (item 3530): the
    following of that end, and the owner's press, which follows the newest end itself, drain past their own
    mark; any other waiting end decides the queue first."""
    return any(waited == thread_id and run_id != following for run_id, waited in ends_to_follow.items())


def drain_blocked(stopping: bool, claimed: bool, active: bool, ending: bool, end_waiting: bool) -> bool:
    """Whether a chat's queue may not start its first message now: the daemon stops, a claim on the chat is
    open, a run works on it, a run of it is ending, or another end of it waits to be followed (item 3530)."""
    return stopping or claimed or active or ending or end_waiting


def several_chat_tasks(cap: int) -> bool:
    """Whether a chat may have several tasks at work at once (``[agent] chat_tasks``, item 2012): only then
    is a queue held for a free task, and only then does an end free one."""
    return cap > 1


def task_at_work(holder_status: RunStatus | None) -> bool:
    """Whether a task's own run works there still, from its stored status (``None`` for no run held here): a
    run whose end is recorded but whose handle is not let go yet works there no longer (item 3458)."""
    return holder_status in WORKING_STATUSES


def holds_for_free_task(at_work: int, cap: int) -> bool:
    """Whether a task's queue is held for a free task: the chat already has ``cap`` tasks at work."""
    return at_work >= cap


def held_for_free_task(hold_reason: str | None) -> bool:
    """Whether a queue's hold is the wait for a free task (``tasks``), the one an end may let go; a hold
    for the owner, or for a crash, stays."""
    return hold_reason == "tasks"


def free_task_order(chat_id: str, lanes: Sequence[str]) -> tuple[str, ...]:
    """The queues an end may free, in order (item 2012): the chat's own first, then its lanes, oldest first
    as the store lists them."""
    return (chat_id, *lanes)


def late_message_text(parent_run_id: str | None, owner_text: str, text: str) -> str | None:
    """The words of a message that reached a run too late to queue at its chat's end (item 2737), or ``None``
    when no queue takes it: a delegated run's thread is no chat (the owner is told it was not read, item 4085).
    The owner's own words win over the text as sent, when the input holds them apart."""
    if parent_run_id is not None:
        return None
    return owner_text if owner_text != "" else text
