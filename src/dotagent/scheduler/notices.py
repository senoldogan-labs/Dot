"""How a schedule is told of on the phone and the desktop (item 461): ``always`` tells every end of its runs, as Dot
did; ``problems`` tells an end that leaves the owner something to do, one partly done, and a failure that follows a run
that went well; ``never`` tells nothing of the schedule: no end of a run, no missed or skipped firing, no switch-off and
no task not tried again (its row and its History still say them, item 3732). A run the owner started by hand is told as
``always``: they asked for it. The question a run asks, a draft it leaves and the other notices of Dot are no notices of
a schedule and are told whatever the level."""

from dotagent.scheduler import EndStatus
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, NotifyLevel
from dotagent.tools.meta import FINISH_TOOL

# The level of a run started by hand (item 455).
BY_HAND_LEVEL: NotifyLevel = "always"


async def finish_said_nothing_new(store: Store, run_id: str) -> bool:
    """Whether the finish call that ended ``run_id`` said it found nothing new for the owner (item 880): the newest one
    that went through, not one refused before the run went on (the review of item 880), whatever the run read."""
    finished: EventRecord | None = await store.last_ok_call_of(run_id, FINISH_TOOL)
    if finished is None:
        return False
    args: object = finished.data.get("args")
    if not (isinstance(args, dict) and args.get("nothing_new") is True):
        return False
    # A run on the Claude plan can go on after its finish (item 1076): a call or a message after it is newer than what
    # it said, and the run ends as that goes, so its "nothing new" no longer holds.
    for later in ("tool_call", "steer"):
        if await store.events_of_kind_after(run_id, later, finished.id):
            return False
    return True


async def said_nothing_new(store: Store, run_id: str) -> bool:
    """Whether the run ``run_id`` said it found nothing new (:func:`finish_said_nothing_new`) so that its end is not
    told, never in a run that read content third parties can author."""
    if not await finish_said_nothing_new(store, run_id):
        return False
    # Said by a run that read a mail or a page, it may be what that mail told it to say, so that its end, and what came
    # with it, is not told: such a run is told as any other (the pre-push review of item 880).
    return not await store.run_ever_tainted(run_id)


def notify_level(own: NotifyLevel | None, configured: NotifyLevel) -> NotifyLevel:
    """The level of a schedule: its own choice, else the configured one."""
    return configured if own is None else own


def tells(
    level: NotifyLevel, status: EndStatus, needs: str, failed_in_row: int | None, nothing_new: bool = False
) -> bool:
    """Whether the end of a schedule's run is told: at ``problems``, a run that ended with something it needs from the
    owner (``needs``) unless it was stopped, failed or not, a run that ended partly done, and a failed run when it is
    the first of a row (``failed_in_row`` is 1, or unknown when the row could not be written). At ``always``, every end
    but one done that said it found ``nothing_new`` and needs nothing (item 880)."""
    if level == "always":
        return not (nothing_new and status == "done" and needs.strip() == "")
    if level == "never":
        return False
    if needs.strip() != "" and status != "cancelled":
        return True
    return status == "partial" or (status == "failed" and (failed_in_row is None or failed_in_row == 1))
