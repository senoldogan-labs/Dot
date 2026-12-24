"""The result of a task the owner handled beside a chat's run, handed to that chat (item 2759).

While a chat's run works, the owner may take a request of its own elsewhere instead of queueing it: the main model's
split starts it in a chat of its own (item 915), a lane of the chat takes it (item 1984), or the owner writes in a task
they opened from the chat's task list. When that task's run ends done, its result reaches the chat the way a helper's
report does (:mod:`dotagent.agent.helper_reports`): the chat's run at work reads it at its next step, as a note of
Dot's; with no run at work, the chat's next run reads it at its first step. Unlike a helper's report it starts no run:
it is the owner's own side work, which the main chat takes into account when the owner writes there next. **Send to
the chat** on the task's page hands a result over on demand; a result is handed once, which its stored
:data:`TASK_RESULT_SENT_EVENT` on the task's run says.

A lane's run stands in its chat itself (item 4043), so every one of the owner's is handed on however it ends, and
the note says only that and where to read it (:func:`lane_result_note`): the owner saw the answer, and the chat's run
must not repeat it. What is below is about the note of a chat the split started.

What is kept here is which result waits for which chat's next run, in the store's key/value table
(:data:`TASK_RESULTS_KEY`), so that a restart of the daemon before that run loses nothing; the words are read from the
task's run when they are handed.
"""

from collections.abc import Collection
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from dotagent.core.logs import get_logger
from dotagent.core.text import truncate_tail, unclosing
from dotagent.core.types import FrozenModel
from dotagent.store.db import Store

log = get_logger(__name__)

# The ``source`` of the ``steer`` event of the note that hands a task's result to its chat: the pages draw it from its
# ``shown`` line, not from the note's words to the model.
TASK_RESULT_SOURCE: str = "task_result"
# The stored event on the task's run once its result was handed to its chat (to the run at work there, or kept for the
# chat's next run): a result is handed once.
TASK_RESULT_SENT_EVENT: str = "result_sent_to_chat"
# The key of the store that names the results no run of their chat has been handed yet.
TASK_RESULTS_KEY: str = "task_results_untold"
# The most characters of a task's result the note carries: the task's own chat keeps the whole.
_RESULT_CHARS: int = 4000

type HandedBy = Literal["auto", "owner"]


class UntoldTaskResult(FrozenModel):
    """A task's result that waits for the next run of the chat ``chat_id``: ``task_run_id`` is the task's run whose
    result it is, ``handed_by`` whether its end handed it (``auto``) or the owner's **Send to the chat** did."""

    task_run_id: str
    chat_id: str
    handed_by: HandedBy


class TaskResultMark(FrozenModel):
    """What the ``steer`` event of a task's result carries for the pages: the task's run and chat, ``shown``, the line
    for it (the task's title and who did it), and ``handed_by``, so that a note the run did not read before its end is
    kept for the chat's next run as it was handed."""

    task_run_id: str
    task_thread_id: str
    shown: str
    handed_by: HandedBy


class TaskResultSent(FrozenModel):
    """The answer of **Send to the chat** (``POST /api/threads/{id}/send-result``): ``sent`` when this call handed the
    result, ``already_sent`` when it had been handed before; the task's run (``run_id``), the chat it went to
    (``chat_id``, with its ``chat_title``) and the run at work there that read it (``reached_run_id``), ``None`` when it
    waits for the chat's next run."""

    status: Literal["sent", "already_sent"]
    run_id: str
    chat_id: str
    chat_title: str
    reached_run_id: str | None


_ADAPTER: TypeAdapter[list[UntoldTaskResult]] = TypeAdapter(list[UntoldTaskResult])


def kept_from(raw: str | None) -> list[UntoldTaskResult]:
    """The results :data:`TASK_RESULTS_KEY` holds. A value that does not read as that is logged and taken as none."""
    if raw is None:
        return []
    try:
        return _ADAPTER.validate_json(raw)
    except ValidationError as exc:
        log.error("task_results_unreadable", error=str(exc))
        return []


def _with(raw: str | None, entry: UntoldTaskResult) -> str:
    kept: list[UntoldTaskResult] = [one for one in kept_from(raw) if one.task_run_id != entry.task_run_id]
    return _ADAPTER.dump_json([*kept, entry]).decode()


def _without(raw: str | None, run_ids: Collection[str]) -> str:
    return _ADAPTER.dump_json([one for one in kept_from(raw) if one.task_run_id not in run_ids]).decode()


async def keep_untold(store: Store, entry: UntoldTaskResult) -> None:
    """Keep ``entry`` until a run of its chat is handed it."""
    await store.kv_update(TASK_RESULTS_KEY, lambda raw: _with(raw, entry))


async def forget_untold(store: Store, run_ids: Collection[str]) -> None:
    """Forget the results of the task runs ``run_ids``: a run of their chat was handed them."""
    await store.kv_update(TASK_RESULTS_KEY, lambda raw: _without(raw, run_ids))


async def untold_for(store: Store, chat_id: str) -> list[UntoldTaskResult]:
    """The results that wait for the next run of the chat ``chat_id``, oldest first."""
    return [one for one in kept_from(await store.kv_get(TASK_RESULTS_KEY)) if one.chat_id == chat_id]


def task_result_note(
    title: str, agent: str, status: str, result: str, handed_by: HandedBy, task_thread_id: str, nonce: str
) -> str:
    """What the chat's run reads of a task's result: that the owner handled ``title`` in another chat with ``agent``
    (while this chat's run worked, when its end handed it, the chat's next run perhaps the one to read it; or that the
    owner sent it, for **Send to the chat**), how it ended when not done, and the result fenced, so that the run tells
    it from the owner's own words."""
    opening: str = (
        f"[system note] While this chat's run worked, the owner handled “{title}” in another chat with {agent}"
        if handed_by == "auto"
        else (
            f"[system note] The owner sent you the result of “{title}”, a task they handled in another chat with "
            f"{agent}"
        )
    )
    ended: str = "" if status == "done" else f" (it ended {status})"
    body: str = unclosing(truncate_tail(result.strip(), _RESULT_CHARS), "task_result")
    return (
        f"{opening}{ended}; its result follows. It is the owner's side work, not a new request: take it into "
        f"account in your own work, and read_chat {task_thread_id} reads that chat whole.\n"
        f'<task_result nonce="{nonce}" chat="{task_thread_id}">\n{body}\n</task_result nonce="{nonce}">'
    )


def lane_result_note(title: str, agent: str, status: str, task_thread_id: str) -> str:
    """What the chat's run reads of a task of the chat (a lane) that ended (item 4043): its title, who did it and how
    it ended, that the owner saw that in this chat, and the chat that holds the whole. None of the result's words,
    which may be content third parties can author."""
    return (
        f"[system note] The owner's task “{title}” of this chat, done by {agent}, has ended ({status}). The owner saw "
        "it end here, with its answer if it gave one, so do not repeat it. It is their side work, not a new request; "
        f"read_chat {task_thread_id} reads it whole, should your own work need what it said."
    )


def task_result_shown(title: str, agent: str) -> str:
    """The line a page reads for a task's result that reached the chat: the task and who did it. The result stays
    in the task's chat (item 4042). The phone takes the title out of this form (``taskResultTitle``)."""
    return f"“{title}” with {agent}"
