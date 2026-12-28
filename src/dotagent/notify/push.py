"""What an event says on the owner's phone: the short words, the route a tap opens and the kind the owner switches. The
Apple push watch (``notify/apns_watch.py``) sends them. They cover an approval or a question a run asked or left, a
draft written for the owner to send, the end of a run, a firing a schedule missed, a start of the daemon after the one
before it did not end cleanly, and what Dot tells the owner on its own: the morning brief and the watchers
(``notify/owner.py``)."""

from typing import Literal

from pydantic import field_validator

from dotagent.agent.approvals import QUESTION_LEFT_EVENT, STAYS_KEY
from dotagent.core.types import FrozenModel
from dotagent.drafts.service import DRAFT_CREATED_EVENT
from dotagent.events import DAEMON_RESTARTED_EVENT, DaemonRestarted
from dotagent.notify.owner import OWNER_TOLD_EVENT, OwnerTold
from dotagent.notify.phone_titles import TOLD_TITLES, told_phone_title
from dotagent.scheduler import (
    SCHEDULE_FOLLOWS_EVENT,
    SCHEDULE_MISSED_EVENT,
    SCHEDULE_RUN_ENDED_EVENT,
    SCHEDULE_SOURCE,
    SCHEDULE_STOPPED_EVENT,
    ScheduleMissed,
    ScheduleRunEnded,
    ScheduleStopped,
)
from dotagent.server import REVIEW_SOURCE
from dotagent.store.db import Store
from dotagent.store.endings import CHECK_TROUBLE, NOT_CONFIRMED, PARTIAL
from dotagent.store.models import RESUME_SOURCE, DraftRecord, EventRecord, RunRecord

_BODY_CHARS: int = 140
_ASKED_KINDS: frozenset[str] = frozenset({"approval_requested", QUESTION_LEFT_EVENT})
_ASKING_TITLE: dict[str, str] = {"question": "Dot has a question", "handoff": "Dot needs your help"}
# The title of the end of a run that is done as far as it can go and waits on the owner (item 2070).
WAITING_TITLE: str = "Dot is waiting for you"
_FINISHED_TITLE: dict[str, str] = {
    "done": "A task is done",
    "failed": "A task failed",
    "cancelled": "A task was stopped",
    "partial": "A task is partly done",
}
_ENDED_TITLE: str = "A task has ended"
_DRAFT_TITLE: dict[str, str] = {"mail": "Dot drafted an email", "message": "Dot drafted a message"}
_MISSED_TITLE: str = "A schedule did not run"
_SWITCHED_OFF_TITLE: str = "A schedule was switched off"
_RESTARTED_TITLE: str = "Dot restarted after an unexpected stop"
type PushState = Literal["idle", "waiting", "done", "failed"]
_FINISHED_STATE: dict[str, PushState] = {"done": "done", "failed": "failed", "partial": "failed"}
type PushGroup = Literal["needs_you", "ready", "done"]
# The three kinds of push the owner switches, each phone for itself (item 1421), and which kind each event of the pushes
# below is told as. A new kind of push names its group here, which is how it joins ``PUSH_KINDS``.
PUSH_GROUPS: tuple[PushGroup, ...] = ("needs_you", "ready", "done")
_GROUP_OF: dict[str, PushGroup] = {
    # A run waits on the owner: an approval, a question, a secret or a hand-off (each is a card of
    # ``approval_requested``, or of ``question_left`` once the run went on without an answer).
    **{kind: "needs_you" for kind in _ASKED_KINDS},
    # Dot's own work broke, which the owner is to look at: a schedule that did not run or was switched off, a restart
    # after an unexpected stop. They remain in their own group so they can be switched
    # independently of task ends.
    SCHEDULE_MISSED_EVENT: "needs_you",
    SCHEDULE_STOPPED_EVENT: "needs_you",
    DAEMON_RESTARTED_EVENT: "needs_you",
    # Something is ready for the owner to look over or hand over: a draft written for them to send, and what Dot tells
    # them on its own (the morning brief, what a watcher found).
    DRAFT_CREATED_EVENT: "ready",
    OWNER_TOLD_EVENT: "ready",
    # Something finished or failed: a run and a schedule's run (told at its schedule's level, ``scheduler.notices``).
    "run_finished": "done",
    SCHEDULE_RUN_ENDED_EVENT: "done",
}
PUSH_KINDS: frozenset[str] = frozenset(_GROUP_OF)


def push_group(kind: str) -> PushGroup | None:
    """The kind of push an event of ``kind`` is told as (item 1421), ``None`` for an event that is no push."""
    return _GROUP_OF.get(kind)


class PushMessage(FrozenModel):
    """What the phone shows, and the route a tap opens. ``phone_title`` is what an alert says in place of ``title``
    (item 3930): one of Dot's fixed titles, a key of the phone's string catalogue."""

    title: str
    phone_title: str
    body: str
    route: str
    state: PushState
    # Sent to every phone, whatever kinds of push it has switched off (a tell of the kind ``guard``, item 4010).
    unmutable: bool = False
    title_tr: str | None = None
    body_tr: str | None = None

    @field_validator("phone_title")
    @classmethod
    def _is_fixed(cls, title: str) -> str:
        """Refuse a title Apple would read that is not one of Dot's fixed ones (item 3933): a watcher's or a flat's own
        words must not leave the Mac unsealed because a new notice passed them here."""
        if title not in PHONE_TITLES:
            raise ValueError("phone_title must be one of PHONE_TITLES")
        return title


def _shorten(text: str) -> str:
    flat: str = " ".join(text.split())
    return flat if len(flat) <= _BODY_CHARS else f"{flat[: _BODY_CHARS - 1]}…"


def _first_line(text: str) -> str:
    """The first line of ``text`` that is not blank; nothing when there is none."""
    return next((line for line in text.splitlines() if line.strip()), "")


def _cut_off(runs: int) -> str:
    if runs == 0:
        return "No task was cut off."
    return "1 task was cut off." if runs == 1 else f"{runs} tasks were cut off."


def finished_message(status: str, result: str, run_id: str) -> PushMessage:
    """The end of a scheduled run: how it ended and the first line of its answer, at the schedule's own notice level."""
    title: str = _FINISHED_TITLE.get(status, _ENDED_TITLE)
    return PushMessage(
        title=title,
        phone_title=title,
        body=_shorten(_first_line(result)),
        route=f"#/runs/{run_id}",
        state=_FINISHED_STATE.get(status, "idle"),
    )


# These fixed task notices have the same words across APNs and desktop notifications. The detailed
# answer or approval stays in its chat. The English strings are also DotNext's APNs localization keys.
_TASK_NOTICE_TR: dict[str, str] = {
    "Dot has a question": "Dot'un bir sorusu var",
    "Dot needs your help": "Dot'un yardımınıza ihtiyacı var",
    "Dot asks for approval": "Dot onay istiyor",
    "A task is done": "Bir görev bitti",
    "A task failed": "Bir görev başarısız oldu",
    "A task is blocked": "Bir görev ilerleyemedi",
    WAITING_TITLE: "Dot sizi bekliyor",
    "A task is not verified": "Bir görev doğrulanmadı",
    "A task is partly done": "Bir görev kısmen bitti",
}
# Every title an alert through Apple may have.
PHONE_TITLES: frozenset[str] = frozenset(
    {
        *_TASK_NOTICE_TR,
        *_FINISHED_TITLE.values(),
        *_DRAFT_TITLE.values(),
        *TOLD_TITLES,
        _ENDED_TITLE,
        _MISSED_TITLE,
        _SWITCHED_OFF_TITLE,
        _RESTARTED_TITLE,
    }
)
_TASK_NOTICE_BODY: str = "Open Dot to see it."
_TASK_NOTICE_BODY_TR: str = "Görmek için Dot'u açın."


def task_notice(title: str, run_id: str, state: PushState) -> PushMessage:
    return PushMessage(
        title=title,
        phone_title=title,
        body=_TASK_NOTICE_BODY,
        route=f"#/runs/{run_id}",
        state=state,
        title_tr=_TASK_NOTICE_TR[title],
        body_tr=_TASK_NOTICE_BODY_TR,
    )


def _told_by_its_schedule(run: RunRecord) -> bool:
    """Whether the end of ``run`` is its schedule's to tell (item 461): a run a schedule started, at its time or by
    hand."""
    return run.source == SCHEDULE_SOURCE


def _finished_notice(event: EventRecord, run: RunRecord) -> PushMessage | None:
    """How a parentless, non-scheduled run ended, once notices from other event kinds are handled."""
    needs: object = event.data.get("needs")
    needed: str = needs.strip() if isinstance(needs, str) else ""
    status: object = event.data.get("status")
    if event.data.get("waiting") is True or (status == "failed" and needed != ""):
        # Done as far as it can go, waiting on the owner (item 2070; such an end carries ``goal_blocked`` too), or
        # failed having said what it needs from them (item 1061): "waiting for you", not "done", "failed" nor
        # "blocked", as the phone shows it.
        return task_notice(WAITING_TITLE, run.id, "waiting")
    if event.data.get("goal_blocked") is True or status == "blocked":
        return task_notice("A task is blocked", run.id, "waiting")
    if status == "done" and event.data.get("quiet_background_look") is True:
        return None
    if status == "done" or (status == "failed" and event.data.get("end_reason") in CHECK_TROUBLE):
        # A run the goal check's own trouble ended failed (it could not run, the provider refused it, its answer
        # was no verdict) finished its work: the pages show it as a finished answer, and so does this (item 2981).
        return task_notice(_FINISHED_TITLE["done"], run.id, "done")
    if status == "failed" and event.data.get("end_reason") == PARTIAL:
        # Its work stands, and an outcome the owner asked for (a plan's page) was not delivered (item 2581).
        return task_notice(_FINISHED_TITLE["partial"], run.id, "failed")
    if status == "failed" and event.data.get("end_reason") in NOT_CONFIRMED:
        # Not done and not a failure of its work (item 2096): an act of it no call was seen to hold, or its end the
        # goal check did not accept (item 2249), as the pages say it.
        return task_notice("A task is not verified", run.id, "failed")
    if status == "failed":
        return task_notice(_FINISHED_TITLE["failed"], run.id, "failed")
    return None


def push_message(event: EventRecord, run: RunRecord) -> PushMessage | None:
    """The message an event of a run is worth, or ``None``: an approval or a question asked or left; a draft written
    for the owner to send (item 314); a successful, failed, blocked or waiting (item 2070) end of a run with no parent,
    apart from a scheduled run, which its schedule tells at its notice level. Nothing of a code review's run (item
    2761): its findings go to a GitHub issue, never to the owner. A routine look with nothing to follow up stays
    in its chat without a Done notice."""
    if run.source == REVIEW_SOURCE:
        return None
    if event.kind in _ASKED_KINDS:
        if event.data.get(STAYS_KEY) is True:
            return None  # told as it was asked (item 4382)
        severity: object = event.data.get("severity")
        title: str = _ASKING_TITLE.get(str(severity), "Dot asks for approval")
        return task_notice(title, run.id, "waiting")
    if event.kind == DRAFT_CREATED_EVENT:
        draft: DraftRecord = DraftRecord.model_validate(event.data)
        about: str = draft.subject if draft.channel == "mail" else draft.body
        return PushMessage(
            title=_DRAFT_TITLE[draft.channel],
            phone_title=_DRAFT_TITLE[draft.channel],
            body=_shorten(f"To {', '.join(draft.to)}: {about}"),
            route=f"#/runs/{run.id}",
            state="waiting",
        )
    if event.kind == "run_finished" and run.parent_run_id is None and not _told_by_its_schedule(run):
        return _finished_notice(event, run)
    return None


async def followed_end(store: Store, event: EventRecord, run: RunRecord) -> bool:
    """Whether ``event`` is the end of ``run`` and a schedule follows it though it did not start it (item 3855): one the
    owner resumed after the daemon's end cut a firing. The schedule tells that end, at its level. The events' order
    decides who tells it: an end stored before the schedule took the run is told as any other's. Only a resumed run is
    looked up."""
    if event.kind != "run_finished" or run.source != RESUME_SOURCE:
        return False
    taken: EventRecord | None = await store.last_event(run.id, SCHEDULE_FOLLOWS_EVENT)
    return taken is not None and taken.id < event.id


def message_group(kind: str, message: PushMessage) -> PushGroup | None:
    """The kind of push ``message``, made of an event of ``kind``, is told as: the end of a run that is blocked or
    waits on the owner (item 2070; its state ``waiting``) with what waits on them, so that the switch of that kind
    decides it; any other as :func:`push_group` says. ``None``, which no switch decides, for one that is not to be
    silenced (``unmutable``)."""
    if message.unmutable:
        return None
    if kind == "run_finished" and message.state == "waiting":
        return "needs_you"
    return push_group(kind)


def notice_message(event: EventRecord) -> PushMessage | None:
    """The message an event of Dot itself (``SYSTEM_RUN_ID``) is worth, or ``None``: a firing a schedule missed, a
    schedule switched off after its runs failed in a row, a start of the daemon after the one before it did not end
    cleanly, and what Dot tells the owner on its own (items 570 and 571)."""
    if event.kind == OWNER_TOLD_EVENT:
        owner: OwnerTold = OwnerTold.model_validate(event.data)
        return PushMessage(
            title=owner.title,
            phone_title=told_phone_title(owner.title, owner.kind),
            body=_shorten(owner.text),
            route=owner.url,
            state="idle",
            unmutable=owner.kind == "guard",
        )
    if event.kind == SCHEDULE_MISSED_EVENT:
        missed: ScheduleMissed = ScheduleMissed.model_validate(event.data)
        return PushMessage(
            title=_MISSED_TITLE,
            phone_title=_MISSED_TITLE,
            body=_shorten(f"{missed.name}: {missed.status}"),
            route="#/settings/schedules",
            state="failed",
        )
    if event.kind == SCHEDULE_RUN_ENDED_EVENT:
        ended: ScheduleRunEnded = ScheduleRunEnded.model_validate(event.data)
        return finished_message(ended.status, ended.result, ended.run_id)
    if event.kind == SCHEDULE_STOPPED_EVENT:
        stopped: ScheduleStopped = ScheduleStopped.model_validate(event.data)
        # Item 3522: the name is clipped, never the how-to-switch-it-back-on.
        tail: str = f": its last {stopped.failures} tasks failed. Switch it back on in Scheduled tasks."
        room: int = _BODY_CHARS - len(tail)
        name: str = stopped.name if len(stopped.name) <= room else f"{stopped.name[: room - 1]}…"
        return PushMessage(
            title=_SWITCHED_OFF_TITLE,
            phone_title=_SWITCHED_OFF_TITLE,
            body=_shorten(f"{name}{tail}"),
            route="#/settings/schedules",
            state="failed",
        )
    if event.kind == DAEMON_RESTARTED_EVENT:
        restarted: DaemonRestarted = DaemonRestarted.model_validate(event.data)
        return PushMessage(
            title=_RESTARTED_TITLE,
            phone_title=_RESTARTED_TITLE,
            body=_cut_off(restarted.runs_cut_off),
            route="#/runs",
            state="failed",
        )
    return None
