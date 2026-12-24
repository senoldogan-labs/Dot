"""A finish that a message of the owner's dropped, on a run handed to another program (item 4104).

Dot's own loop ends a run at its finish. The turn of a program goes on after it, and the owner can write meanwhile: what
the finish said is then older than the owner's word, so the model is sent back to finish the whole. When it never does,
the run ends as the dropped finish said, with the plain replies since.
"""

from dotagent.agent.loop import RunOutcome
from dotagent.core.types import FrozenModel
from dotagent.tools.meta import FinishArgs


class DroppedFinish(FrozenModel):
    """A dropped finish and the plain replies of the model since, which no finish has said yet."""

    finish: FinishArgs
    replies: tuple[str, ...]


def dropped_by_message(finish: FinishArgs, before: DroppedFinish | None) -> DroppedFinish:
    """``finish`` as the dropped one, with the replies since the one ``before`` it that it does not say itself."""
    replies: tuple[str, ...] = () if before is None else before.replies
    return DroppedFinish(finish=finish, replies=tuple(one for one in replies if not _says(finish.answer, one)))


def with_reply(dropped: DroppedFinish, reply: str) -> DroppedFinish:
    """``dropped`` with a plain ``reply`` that came after it, unless it holds those words already."""
    if any(_says(said, reply) for said in (dropped.finish.answer, *dropped.replies)):
        return dropped
    return dropped.model_copy(update={"replies": (*dropped.replies, reply)})


def _says(text: str, reply: str) -> bool:
    """Whether ``reply`` stands in ``text`` as lines of its own: a "4" that answers a question is not in "14 files"."""
    return f"\n{reply}\n" in f"\n{text}\n"


def after_work(dropped: DroppedFinish | None) -> DroppedFinish | None:
    """What is left of ``dropped`` once the model called a tool since: a finish that had not got there is no longer
    true, since the owner's word may have been what it lacked (item 1076); the report of one that had stands."""
    return dropped if dropped is not None and dropped.finish.success else None


def ended_as(finish: FinishArgs, result: str) -> RunOutcome:
    """How a run ends as ``finish`` says, in the words ``result``: done only when it succeeded, with what it needs from
    the owner. The questions it named count: a claim of success is not reached while they are pending (item 2502)."""
    return RunOutcome(
        status="done" if finish.success else "failed",
        result=result,
        needs=finish.needs_from_user or "",
        owner_questions=len(finish.questions or []),
    )


def dropped_outcome(dropped: DroppedFinish, unanswered: RunOutcome | None) -> RunOutcome:
    """How a run ends whose model never finished again: as the dropped finish said, never done where that one said it
    had not got there, with its answer and the replies since. ``unanswered`` is the failure of a model that gave the
    message nothing but empty replies (:func:`~dotagent.agent.loop.uncalled_finish`): it follows the answer."""
    ended: RunOutcome = ended_as(dropped.finish, "\n\n".join((dropped.finish.answer, *dropped.replies)))
    if unanswered is None:
        return ended
    return unanswered.model_copy(update={"result": f"{ended.result}\n\n{unanswered.result}", "needs": ended.needs})
