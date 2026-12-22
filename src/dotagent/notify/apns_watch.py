"""What Dot's iPhone app hears of the daemon (item 997): the events the web app's Web Push tells as alerts, and the
one Live Activity of the phone, a row for each run of the owner's (item 1093).

A run of the owner's (no run delegated it, and no schedule, watcher, own initiative or reply started it) is a row of
the activity from its start: it works, waits for the owner (an approval asks), works again once answered, and ends
done, failed or stopped; an ended row stays :data:`DISMISS_AFTER_S`. The activity shows the runs at work first, then
those that ended last, at most :data:`FLEET_ROWS`, and how many are at work. The app opens it itself when the owner
starts a run on the phone, which brings no notification; it sends back the activity's token, and every change after
goes to that token; once no row is left the activity ends and goes. A run started on the Mac opens none, but for a
phone that gave its push-to-start token (item 1425): when the phone shows no activity, a
run of Dot's own that works, or any run that has worked :data:`START_AFTER_S`, starts one by push, with the alert Apple
requires, at most once in :data:`START_EVERY_S`. While a run works its row says what it does now
(item 1004: thinking, browsing the web, running a command; :mod:`dotagent.notify.live_now`), the activity changed for
that at most once every :data:`PROGRESS_EVERY_S`, the latest step kept rather than each one sent: the steps come faster
than Apple lets a Live Activity change, and a run that starts, waits or ends is told at once."""

import asyncio
import json
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from functools import partial
from typing import Literal

from pydantic import ValidationError

from dotagent.agent.held_secrets import all_held_values
from dotagent.core.errors import DotError, NotFoundError, StoreError
from dotagent.core.logs import get_logger
from dotagent.core.retry import LaterTries, RetryPolicy
from dotagent.core.text import redact_known
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.evals import EVAL_SOURCE
from dotagent.events import SYSTEM_RUN_ID, Subscription
from dotagent.notify.apns import (
    DISMISS_AFTER_S,
    DOT_NEXT_TOPIC,
    FLEET_ID,
    FLEET_ROWS,
    WAKE_PAYLOAD,
    ApnsNotSent,
    ApnsReply,
    ApnsSender,
    FleetState,
    LiveState,
    LiveStatus,
    PushPriority,
    addressed,
    alert_payload,
    approval_payload,
    badged,
    gone,
    live_end_payload,
    live_start_payload,
    live_update_payload,
    localized_alert_payload,
    localized_approval_payload,
    localized_live_start_payload,
    short_title,
)
from dotagent.notify.live_now import PROGRESS_KINDS, THINKING, WAITING, WORKING, LiveNow, live_now
from dotagent.notify.live_start import forget_live_start_token, live_start_token_of
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.notify.private_preview import (
    Outcome,
    PreviewKeys,
    ShownStep,
    TaskPreview,
    opted_in,
    private_alert,
)
from dotagent.notify.push import (
    PUSH_KINDS,
    PushGroup,
    PushMessage,
    followed_end,
    message_group,
    notice_message,
    push_message,
)
from dotagent.notify.settings import push_settings_of
from dotagent.proactive import UNWATCHED_SOURCES
from dotagent.secrets import known_secrets
from dotagent.server import REVIEW_SOURCE
from dotagent.store.db import Store
from dotagent.store.models import OWNER_SOURCE, WORKING_STATUSES, ApnsDevice, EventRecord, LiveActivity, RunRecord

log = get_logger(__name__)

# The app gave the token of the Live Activity (``POST /api/phone/apns/activity``), a live event of Dot's own: the
# activity is told the rows as they stand now, which changed while the token was on its way.
LIVE_REGISTERED_EVENT: str = "live_activity_registered"
# What the app hears: the alerts of Web Push, a run's start, an answer that lets a waiting run work again, and a Live
# Activity's token.
APNS_KINDS: frozenset[str] = frozenset(
    {*PUSH_KINDS, *PROGRESS_KINDS, "run_started", "approval_decided", LIVE_REGISTERED_EVENT}
)
# What makes a run wait for the owner: an approval or a question it asks. A question it leaves for later does not.
_WAITS: frozenset[str] = frozenset({"approval_requested"})
_ENDED: dict[str, tuple[LiveStatus, LiveNow]] = {
    "done": ("done", LiveNow(kind="done", line="Done")),
    "failed": ("failed", LiveNow(kind="failed", line="Failed")),
    "cancelled": ("failed", LiveNow(kind="failed", line="Stopped")),
}
_ENDED_ELSE: tuple[LiveStatus, LiveNow] = ("failed", LiveNow(kind="failed", line="Ended"))
# How often a run's Live Activity is told what it does now, at most.
PROGRESS_EVERY_S: float = 4.0
_AT_ONCE: PushPriority = "10"
_WHEN_IT_SUITS: PushPriority = "5"
_WAIT_S: float = 1.0
# The approvals the lock screen answers: a step of low or medium risk. A step of high risk (money, a message or a post
# sent for the owner, a credential: ``policy.engine.approval_severity``) opens Dot, where the owner sees the amount or
# the receiver first; so do a question (it wants words), a secret (its value) and a handoff (the owner's hands on the
# Mac).
_ANSWERABLE: frozenset[str] = frozenset({"low", "medium"})
# A step's summary longer than this is not sealed for the notification (item 3726), which would not show it whole: the
# phone then offers no Allow there. It also keeps the alert under the 4096 bytes Apple takes.
_STEP_CHARS: int = 400
# What a summary that was cut short holds: the mark a tool's clip ends with, and ``core.text.truncate_middle``'s.
_CUT_MARKS: tuple[str, ...] = ("…", "chars omitted]...")
_DOT: str = "Dot"
# How long iOS keeps a Live Activity at work (eight hours, then it ends it): a token older than that is of an activity
# that is no more, and the app opens a new one at the next run it starts.
ACTIVITY_LIFE_S: float = 8 * 3600.0
# How long an activity the app opened waits for a row (item 1096): its token may come before the run's start, and a
# request that started no run after all (a message queued behind a held queue) opened it for nothing, which then ends.
OPEN_WAIT_S: float = 60.0
# How often the rows at work are read against their runs, which may have ended where the feed did not tell (item 1108).
CHECK_EVERY_S: float = 60.0
# The title of an alert of a message Dot wrote to the owner.
TOLD_TITLE: str = "Dot has a message for you"
# When a phone whose app shows no Live Activity is sent one by push (item 1425): at most one start for a phone in this
# long, for a run nobody watches at once and for any other once it has worked :data:`START_AFTER_S`. The sources that
# start at once are the runs of Dot's own that are rows of the activity: a command that ended in the background
# (``agent.manager.BACKGROUND_SOURCE``, which a test pins). A schedule's run is no row (``UNWATCHED_SOURCES``, item
# 1096), so it cannot start one.
START_EVERY_S: float = 600.0
START_AFTER_S: float = 30.0
START_AT_ONCE: frozenset[str] = frozenset({"background"})
# How often the rows at work are read for a start they have earned by working long.
START_CHECK_S: float = 5.0
# What APNs answers a push it took.
_APNS_OK: int = 200
# The answers of APNs that say it did not take a push and may when it is sent again: too many pushes, and its own
# fault. An alert so answered, or one APNs was not connected to for, is tried again (item 3880): after 10 s, then twice
# more, each within 40 s.
_NOT_TAKEN: frozenset[int] = frozenset({429, 500, 503})
ALERT_AGAIN: RetryPolicy = RetryPolicy(attempts=3, base_delay_s=10.0, max_delay_s=40.0)
# How long an end APNs did not take waits before it goes again (item 3246). Until APNs takes the end, or says its token
# is gone, the activity stays stored: a forgotten one was never ended and stood "Working" on the phone for hours.
END_RETRY_S: float = 30.0
# The answers of APNs after which a push may go through when sent again: an old provider token, too many pushes, and
# its own fault.
_TRIED_AGAIN: frozenset[int] = frozenset({403, 429, 500, 503})


def approval_answerable(event: EventRecord) -> str | None:
    """The id of the approval ``event`` asks for when the lock screen may answer it (item 1008): a yes or a no to a
    step of low or medium risk (:data:`_ANSWERABLE`); ``None`` otherwise, and the alert opens Dot."""
    if event.kind != "approval_requested" or event.data.get("severity") not in _ANSWERABLE:
        return None
    approval_id: object = event.data.get("approval_id")
    return approval_id if isinstance(approval_id, str) and approval_id else None


def shown_step(event: EventRecord) -> ShownStep | None:
    """The step the notification of an answerable approval must show before it offers to allow it (item 3726): the
    step's own summary, as its card keeps it. ``None`` when ``event`` asks no such approval, or its summary is not the
    whole step (it shows the start alone, or was cut) or is too long to show."""
    approval: str | None = approval_answerable(event)
    args: object = event.data.get("args")
    if approval is None or not isinstance(args, dict) or args.get("body"):
        return None
    summary: object = args.get("summary")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > _STEP_CHARS:
        return None
    if any(mark in summary for mark in _CUT_MARKS):
        return None
    return ShownStep(approval=approval, summary=summary)


# The sources of runs that have no Live Activity beside the unwatched ones: an eval's, and a code review's (item 2761).
_NOT_LIVE: frozenset[str] = frozenset({EVAL_SOURCE, REVIEW_SOURCE})


def follows_live(run: RunRecord) -> bool:
    """Whether a run has a Live Activity: the owner's own, not a helper's, a schedule's, a code review's (item 2761)
    or Dot's own work."""
    return run.parent_run_id is None and run.source not in UNWATCHED_SOURCES and run.source not in _NOT_LIVE


def live_state(run: RunRecord, title: str, agent: str, status: LiveStatus, now: LiveNow) -> LiveState:
    return LiveState(
        runId=run.id,
        title=short_title(title),
        agent=agent,
        status=status,
        kind=now.kind,
        line=now.line,
        startedAt=run.created_at,
    )


class _Row(FrozenModel):
    """A run as the activity shows it, when it ended (``None`` while it is at work) and the source that started it."""

    state: LiveState
    ended_at: float | None
    source: str


def fleet_state(rows: Mapping[str, _Row]) -> FleetState:
    """The activity's state of ``rows``: the runs at work, the newest first, then those that ended, the last to end
    first, at most :data:`FLEET_ROWS`."""
    working: list[_Row] = sorted(
        (row for row in rows.values() if row.ended_at is None), key=lambda row: -row.state.startedAt
    )
    ended: list[_Row] = sorted(
        (row for row in rows.values() if row.ended_at is not None), key=lambda row: -(row.ended_at or 0.0)
    )
    return FleetState(active=len(working), rows=tuple(row.state for row in [*working, *ended][:FLEET_ROWS]))


def apns_message(event: EventRecord, message: PushMessage) -> PushMessage:
    """``message`` as APNs may carry it: a message Dot wrote to the owner has a title of its own words, which Apple
    would read, so it goes as :data:`TOLD_TITLE`; every other title is one of Dot's fixed ones."""
    return message.model_copy(update={"title": TOLD_TITLE}) if event.kind == OWNER_TOLD_EVENT else message


class ApprovalAlert(FrozenModel):
    """A lock-screen approval alert's APNs payload, push-settings group, the message it was made of (which a private
    preview is described from, as a plain alert's is) and the step that preview may carry (:func:`shown_step`)."""

    payload: JsonObject
    group: PushGroup | None
    message: PushMessage
    step: ShownStep | None


class RowChange(FrozenModel):
    """How an event changes the Live Activity row of a watched run."""

    status: LiveStatus
    doing: LiveNow
    ended_at: float | None


def system_alert(event: EventRecord) -> PushMessage | None:
    """The alert a system event (:data:`SYSTEM_RUN_ID`) sends over APNs, or ``None`` when it sends none."""
    notice: PushMessage | None = notice_message(event)
    return apns_message(event, notice) if notice is not None else None


def run_alert(event: EventRecord, run: RunRecord, topic: str) -> ApprovalAlert | PushMessage | None:
    """What alert ``event`` sends for ``run`` on ``topic``, or ``None`` when ``event`` sends no alert."""
    message: PushMessage | None = push_message(event, run) if event.kind in PUSH_KINDS else None
    if message is None:
        return None
    answerable: str | None = approval_answerable(event)
    if answerable is not None:
        # One approval, one push: the answerable alert replaces the plain task alert for this event on every
        # topic, Dot Next's included (item 3603); nothing else sends an approval alert for the same event.
        payload: JsonObject = (
            localized_approval_payload(message.title, message.route, answerable)
            if topic == DOT_NEXT_TOPIC
            else approval_payload(message.title, message.route, answerable)
        )
        return ApprovalAlert(
            payload=payload, group=message_group(event.kind, message), message=message, step=shown_step(event)
        )
    return message


def row_change(event: EventRecord, run: RunRecord, now: float) -> RowChange | None:
    """The change ``event`` makes to ``run``'s Live Activity row, or ``None`` when the row stays as it is."""
    if event.kind == "run_started":
        return RowChange(status="working", doing=THINKING, ended_at=None)
    if event.kind in (*_WAITS, "approval_decided"):
        if run.status not in WORKING_STATUSES:
            # An answer to a question a run left, or to a step it held, comes after it ended: its row stays as it ended.
            return None
        if event.kind in _WAITS:
            return RowChange(status="waiting", doing=WAITING, ended_at=None)
        return RowChange(status="working", doing=WORKING, ended_at=None)
    if event.kind == "run_finished":
        ended, last = _ENDED.get(str(event.data.get("status", run.status)), _ENDED_ELSE)
        return RowChange(status=ended, doing=last, ended_at=now)
    return None


_PREVIEW_OUTCOMES: dict[str, Outcome] = {
    "A task is blocked": "blocked",
    "A task is partly done": "partial",
    "A task is not verified": "unverified",
}


def _made_image(event: EventRecord) -> bool:
    images = event.data.get("images")
    return (
        event.data.get("tool") == "generate_image"
        and event.data.get("ok") is True
        and isinstance(images, list)
        and bool(images)
    )


def _generic_fleet(state: FleetState) -> FleetState:
    # A Live Activity shows on a locked phone, and the key that opens a private preview is readable only when unlocked.
    # A phone that turned Private task previews on is told this: no chat name, bot name or step goes over APNs to it.
    rows: tuple[LiveState, ...] = tuple(
        row.model_copy(update={"title": "Dot", "agent": "", "kind": row.status, "line": _GENERIC_LINE[row.status]})
        for row in state.rows
    )
    return state.model_copy(update={"rows": rows})


_GENERIC_LINE: dict[LiveStatus, str] = {
    "working": "Working",
    "waiting": "Waiting for you",
    "done": "Done",
    "failed": "Failed",
}


def _masked(text: str) -> str | None:
    """``text`` with the secrets Dot holds masked, or ``None`` when they cannot be read."""
    try:
        protected = (*known_secrets(filled=True), *all_held_values())
    except (OSError, UnicodeError):
        return None
    return redact_known(text, protected)


def _safe_bot_name(name: str) -> str:
    masked: str | None = _masked(name)
    if masked is None:
        return _DOT  # If credentials cannot be read, use the fixed label rather than display an unmasked name.
    return "".join(char for char in masked if char.isprintable())


def _safe_step(step: ShownStep) -> ShownStep | None:
    """``step`` with its secrets masked, or ``None`` when they cannot be read: no unmasked summary is sent, and without
    one the notification offers no Allow."""
    summary: str | None = _masked(step.summary)
    if summary is None:
        log.warning("apns_step_not_masked", approval_id=step.approval)
        return None
    return step.model_copy(update={"summary": summary})


async def _with_step(preview: TaskPreview | None, step: ShownStep | None) -> TaskPreview | None:
    """``preview`` carrying ``step`` where there are both."""
    if preview is None or step is None:
        return preview
    return preview.model_copy(update={"step": await asyncio.to_thread(_safe_step, step)})


def _not_sent(error: Exception) -> bool:
    return isinstance(error, ApnsNotSent)


def _alert_lost(phone_id: str, error: DotError) -> None:
    log.warning("apns_alert_failed", phone=phone_id, error=error.message)


class ApnsWatch:
    """Sends the app what the events say, each device and activity on its own: one that fails keeps no other from
    its push, and one APNs calls gone is forgotten."""

    def __init__(
        self,
        store: Store,
        sender: ApnsSender,
        badge: Callable[[], Awaitable[int]] | None = None,
        preview_keys: PreviewKeys | None = None,
    ) -> None:
        self._store: Store = store
        self._sender: ApnsSender = sender
        self._preview_keys: PreviewKeys = PreviewKeys() if preview_keys is None else preview_keys
        # How many things wait on the owner (item 1422): the number an alert sets the app's badge to. None: no badge.
        self._badge: Callable[[], Awaitable[int]] | None = badge
        # The runs the activity shows, by id (item 1093).
        self._rows: dict[str, _Row] = {}
        # When the activity was last told, and whether a step came since that waits its turn (item 1004).
        self._told_at: float = 0.0
        self._due: bool = False
        # When the oldest activity kept with no row to show was registered, while one is (item 1096).
        self._empty_at: float | None = None
        # When the rows at work were last read against their runs (item 1108).
        self._checked_at: float = 0.0
        self._others: set[str] = set()
        # The phones a Live Activity was started on by push (item 1425), each with when and for which runs: another
        # start waits :data:`START_EVERY_S` and a run that is new.
        self._started: dict[str, tuple[float, frozenset[str]]] = {}
        # When the rows at work were last read for a start.
        self._start_checked_at: float = 0.0
        # When an end failed that goes again after :data:`END_RETRY_S`, while one did (item 3246).
        self._end_failed_at: float | None = None
        # The alerts that surely did not go and are tried again (item 3880), each phone's on its own.
        self._again: LaterTries = LaterTries(ALERT_AGAIN)

    async def settled(self) -> None:
        """Wait until no alert is left to try again."""
        await self._again.settled()

    async def close(self) -> None:
        await self._again.close()

    async def _forget_if_gone(self, device: ApnsDevice, reply: ApnsReply) -> None:
        # The opt-in stays: it holds nothing private, and a phone that registers as its old token is refused must not
        # lose the choice it has just sent (item 3725).
        if gone(reply) and await self._store.delete_gone_apns_device(device.phone_id, device.device_token):
            self._preview_keys.forget_device(device.phone_id, device.device_token)
            log.info("apns_device_gone", phone=device.phone_id, status=reply.status, reason=reply.reason)

    async def alert(self, message: PushMessage, kind: str, *, run: RunRecord | None = None) -> None:
        group: PushGroup | None = message_group(kind, message)
        if self._sender.topic != DOT_NEXT_TOPIC:
            await self._alert(alert_payload(message.title, message.route), group, None)
        elif message.title_tr is not None:
            await self._alert(
                localized_alert_payload(message.title, message.route), group, await self._preview(run, message)
            )
        else:
            log.info("apns_notice_outside_dotnext_task_alerts", kind=kind)

    async def _preview(self, run: RunRecord | None, message: PushMessage) -> TaskPreview | None:
        try:
            return await self._describe(run, message)
        except (StoreError, sqlite3.Error, ValidationError, json.JSONDecodeError):
            # The optional record lookup must not lose the task alert; never log a record or its error text.
            log.warning("apns_preview_record_unavailable")
            return None

    async def _describe(self, run: RunRecord | None, message: PushMessage) -> TaskPreview | None:
        if run is None or not self._preview_keys.enrolled():
            return None
        name: str = _DOT
        if run.agent_id is not None:
            # Model-authored agent metadata is not allowed in a preview. A deleted bot is just Dot.
            with suppress(NotFoundError):
                bot_record = await self._store.get_agent(run.agent_id)
                if bot_record.made_by is None and bot_record.source in {OWNER_SOURCE, ""}:
                    name = await asyncio.to_thread(_safe_bot_name, bot_record.name)
        bot: str = short_title(name) or _DOT
        return TaskPreview(bot=bot, outcome=await self._outcome(run, message))

    async def _outcome(self, run: RunRecord, message: PushMessage) -> Outcome:
        if message.state == "done":
            # Use only the executor's receipt, never its textual output, file ID, prompt or arguments.
            results: list[EventRecord] = await self._store.events_of_kind(run.id, "tool_result", 32)
            return "image" if any(_made_image(event) for event in results) else "done"
        return _PREVIEW_OUTCOMES.get(message.title, "waiting" if message.state == "waiting" else "failed")

    def _device_alert(self, device: ApnsDevice, payload: JsonObject, preview: TaskPreview | None) -> JsonObject:
        """``payload`` for ``device``: naming its pairing, with the sealed preview where the phone opted in. The badge
        stays in the visible payload, so a locked or opted-in phone counts what waits as every other does."""
        named: JsonObject = addressed(payload, device.phone_id)
        key: bytes | None = self._preview_keys.key_for(device.phone_id, device.device_token)
        if key is None or preview is None:
            return named
        return private_alert(named, preview, key, device.phone_id, int(time.time()))

    async def _fleet_for(self, device: ApnsDevice, state: FleetState) -> FleetState:
        """``state`` as ``device`` may be told it: Dot Next's phone that turned Private task previews on gets only the
        generic rows; any other phone gets the chat title, the bot's name and the step, as before (item 2984). The
        opt-in is read from what the phone enrolled and from what the daemon kept of it, so a restart that lost the
        key does not open the lock screen to the chat's text before the phone enrolls again (item 3024)."""
        if self._sender.topic == DOT_NEXT_TOPIC and (
            self._preview_keys.enrolled_phone(device.phone_id) or await opted_in(self._store, device.phone_id)
        ):
            return _generic_fleet(state)
        return state

    async def _badged(self, payload: JsonObject) -> JsonObject:
        """``payload`` with the badge of what waits on the owner (item 1422); as it was when that cannot be counted: an
        alert is not lost for its badge."""
        if self._badge is None:
            return payload
        try:
            return badged(payload, await self._badge())
        except DotError as error:
            log.warning("apns_badge_not_counted", error=error.message)
            return payload
        except ValidationError as error:
            # A stored record that cannot be read ends no push: the alert goes without the badge.
            log.warning("apns_badge_not_counted", error=str(error))
            return payload

    async def _alert(self, payload: JsonObject, group: PushGroup | None, preview: TaskPreview | None) -> None:
        """Send ``payload``, an alert told as the kind of push ``group``
        (:func:`dotagent.notify.push.message_group`), to every phone that is told pushes of that kind (item 1421: each
        phone switches the three kinds of :data:`dotagent.notify.push.PUSH_GROUPS` for itself)."""
        payload = await self._badged(payload)
        for device in await self._store.list_apns_devices():
            if group is not None and not (await push_settings_of(self._store, device.phone_id)).wants(group):
                log.info("apns_alert_switched_off", phone=device.phone_id, group=group)
                continue
            once: Callable[[], Awaitable[None]] = partial(
                self._alert_once, device, self._device_alert(device, payload, preview)
            )
            try:
                await once()
            except ApnsNotSent as error:
                log.warning("apns_alert_failed", phone=device.phone_id, error=error.message)
                self._again.add(f"apns_alert:{device.phone_id}", once, _not_sent, partial(_alert_lost, device.phone_id))
            except DotError as error:
                log.warning("apns_alert_failed", phone=device.phone_id, error=error.message)

    async def _alert_once(self, device: ApnsDevice, payload: JsonObject) -> None:
        reply: ApnsReply = await self._sender.send(device.environment, device.device_token, "alert", _AT_ONCE, payload)
        if reply.status in _NOT_TAKEN:
            raise ApnsNotSent("APNs did not take the alert", {"status": reply.status, "reason": reply.reason})
        await self._forget_if_gone(device, reply)

    async def _title_and_agent(self, run: RunRecord) -> tuple[str, str]:
        title: str = (await self._store.get_thread(run.thread_id)).title
        agent: str = _DOT if run.agent_id is None else (await self._store.get_agent(run.agent_id)).name
        return title, agent

    async def _row(self, run: RunRecord, status: LiveStatus, doing: LiveNow, ended_at: float | None) -> None:
        """Make ``run``'s row say ``status`` and ``doing``: its title and agent read once, when it is new."""
        shown: _Row | None = self._rows.get(run.id)
        if shown is None:
            title, agent = await self._title_and_agent(run)
            state: LiveState = live_state(run, title, agent, status, doing)
        else:
            state = shown.state.model_copy(update={"status": status, "kind": doing.kind, "line": doing.line})
        self._rows[run.id] = _Row(state=state, ended_at=ended_at, source=run.source)
        self._empty_at = None

    async def _tell(self, priority: PushPriority, now: float) -> None:
        """Tell every phone's activity the rows as they stand: an update where the app gave the activity's token, and
        the end once no row is left, but to one opened less than :data:`OPEN_WAIT_S` ago, which :meth:`flush` ends then
        if no row came. A phone whose app opened none is told nothing (item 1096). An end that did not go through goes
        again (:meth:`_end`, item 3246)."""
        fleet: FleetState = fleet_state(self._rows)
        self._told_at = now
        self._due = False
        self._end_failed_at = None
        activities: dict[str, LiveActivity] = {
            activity.phone_id: activity for activity in await self._store.live_activities_of(FLEET_ID)
        }
        for device in await self._store.list_apns_devices():
            activity: LiveActivity | None = activities.get(device.phone_id)
            state: FleetState = await self._fleet_for(device, fleet)
            # Its age counts from its first token (a token that turns keeps it, ``Store.set_live_activity``): a new
            # activity is told only once the row of the one before is gone (its end, its age, the app's forget).
            if activity is not None and now - activity.created_at >= ACTIVITY_LIFE_S:
                # iOS has ended it: the token goes nowhere, and the app opens a new one at the next run it starts.
                await self._store.delete_live_activity(FLEET_ID, device.phone_id)
                activity = None
            if self._sender.topic == DOT_NEXT_TOPIC and activity is not None and state.rows and state.active == 0:
                await self._end(device, activity.token, state, now)
            elif not state.rows:
                if activity is not None and now - activity.created_at < OPEN_WAIT_S:
                    opened: float = activity.created_at
                    self._empty_at = opened if self._empty_at is None else min(self._empty_at, opened)
                elif activity is not None:
                    await self._end(device, activity.token, state, now)
            elif activity is not None:
                reply: ApnsReply | None = await self._send(
                    device, activity.token, priority, live_update_payload(state, now)
                )
                if reply is not None and gone(reply):
                    await self._store.delete_live_activity(FLEET_ID, device.phone_id)

    async def _end(self, device: ApnsDevice, token: str, state: FleetState, now: float) -> None:
        """End ``device``'s activity, and forget it unless the end may go through when sent again (item 3246): no answer
        or one of :data:`_TRIED_AGAIN` keeps it stored, and :meth:`flush` sends the end again after
        :data:`END_RETRY_S`, until :data:`ACTIVITY_LIFE_S` says iOS has ended it."""
        reply: ApnsReply | None = await self._send(device, token, _AT_ONCE, live_end_payload(state, now))
        if reply is None or reply.status in _TRIED_AGAIN:
            self._end_failed_at = now
            return
        await self._store.delete_live_activity(FLEET_ID, device.phone_id)

    async def _send(
        self, device: ApnsDevice, token: str, priority: PushPriority, payload: JsonObject
    ) -> ApnsReply | None:
        """Send a push to an activity; what APNs answered, or ``None`` when it could not be reached."""
        try:
            reply: ApnsReply = await self._sender.send(device.environment, token, "liveactivity", priority, payload)
        except DotError as error:
            log.warning("apns_live_update_failed", phone=device.phone_id, error=error.message)
            return None
        if reply.status != _APNS_OK:
            log.warning("apns_live_push_refused", phone=device.phone_id, status=reply.status, reason=reply.reason)
        return reply

    async def _start_where_none_shows(self, now: float) -> None:
        """Start the Live Activity by push (item 1425, iOS 17.2 and later) on every phone whose app gave its
        push-to-start token, shows none and was not started on in
        :data:`START_EVERY_S`, when a row at work is worth it: a run nobody watches, or one that has worked
        :data:`START_AFTER_S`. The start carries the rows as they stand, and an alert with a fixed title and line, which
        Apple requires of it. The token the activity then sends goes the way it did when the app opened one
        (``POST /api/phone/apns/activity``)."""
        self._start_checked_at = now
        worth: frozenset[str] = frozenset(
            run_id
            for run_id, row in self._rows.items()
            if row.ended_at is None and (row.source in START_AT_ONCE or now - row.state.startedAt >= START_AFTER_S)
        )
        if not worth:
            return
        showing: set[str] = {activity.phone_id for activity in await self._store.live_activities_of(FLEET_ID)}
        fleet: FleetState = fleet_state(self._rows)
        for device in await self._store.list_apns_devices():
            if device.phone_id in showing:
                continue
            started: tuple[float, frozenset[str]] | None = self._started.get(device.phone_id)
            if started is not None and (now - started[0] < START_EVERY_S or worth <= started[1]):
                continue
            token: str | None = await live_start_token_of(self._store, device.phone_id)
            if token is None:
                continue
            state: FleetState = await self._fleet_for(device, fleet)
            start_payload: JsonObject = (
                localized_live_start_payload(state, now, device.phone_id)
                if self._sender.topic == DOT_NEXT_TOPIC
                else live_start_payload(state, now, device.phone_id)
            )
            # The attempt counts for the time, sent or not: a push service that fails is not asked again every few
            # seconds. The runs count only once a start went out for them, so that one that failed is tried again for
            # them when :data:`START_EVERY_S` is over.
            self._started[device.phone_id] = (now, frozenset() if started is None else started[1])
            try:
                reply: ApnsReply = await self._sender.send(
                    device.environment, token, "liveactivity", _AT_ONCE, start_payload
                )
            except DotError as error:
                log.warning("apns_live_start_failed", phone=device.phone_id, error=error.message)
                continue
            if gone(reply):
                # Its start token is no use (the app gives a new one when iOS changes it); the device's own stands.
                await forget_live_start_token(self._store, device.phone_id)
                log.info("apns_live_start_token_gone", phone=device.phone_id, status=reply.status, reason=reply.reason)
            elif reply.status == _APNS_OK:
                self._started[device.phone_id] = (now, worth)
                log.info("apns_live_started", phone=device.phone_id, runs=len(worth))
            else:
                log.warning("apns_live_start_refused", phone=device.phone_id, status=reply.status, reason=reply.reason)

    async def _on_live_registered(self, now: float) -> None:
        # The app opens the activity as the run it starts is made, and its token may come before the run's start:
        # an activity of no row yet waits for it (:data:`OPEN_WAIT_S`). Initialize any new working row before
        # DotNext considers ending a newly registered card that still has rows from earlier runs.
        if self._sender.topic == DOT_NEXT_TOPIC:
            await self.settle(now)
        else:
            await self._tell(_AT_ONCE, now)

    async def _on_system_event(self, event: EventRecord) -> None:
        notice: PushMessage | None = system_alert(event)
        if notice is not None:
            await self.alert(notice, event.kind)

    async def _alert_for_run(self, event: EventRecord, run: RunRecord) -> None:
        if await followed_end(self._store, event, run):
            return
        alert: ApprovalAlert | PushMessage | None = run_alert(event, run, self._sender.topic)
        if isinstance(alert, ApprovalAlert):
            preview: TaskPreview | None = (
                await self._preview(run, alert.message) if self._sender.topic == DOT_NEXT_TOPIC else None
            )
            await self._alert(alert.payload, alert.group, await _with_step(preview, alert.step))
        elif alert is not None:
            await self.alert(alert, event.kind, run=run)

    def _track_unwatched(self, event: EventRecord, run_id: str) -> None:
        # Known as no row's while it works, so that its steps are passed over without a read.
        if event.kind == "run_finished":
            self._others.discard(run_id)
        else:
            self._others.add(run_id)

    async def _update_run_row(self, event: EventRecord, run: RunRecord, now: float) -> None:
        if not follows_live(run):
            self._track_unwatched(event, run.id)
            return
        change: RowChange | None = row_change(event, run, now)
        if change is None:
            return
        if event.kind == "run_finished":
            self._others.discard(run.id)
        await self._row(run, change.status, change.doing, change.ended_at)
        await self._tell(_AT_ONCE, now)
        if event.kind == "run_started":
            await self._start_where_none_shows(now)

    async def on_event(self, event: EventRecord, now: float) -> None:
        """Send what ``event`` says: an alert as Web Push would, and the change of the run's row."""
        if event.kind == LIVE_REGISTERED_EVENT:
            await self._on_live_registered(now)
            return
        if event.run_id == SYSTEM_RUN_ID:
            await self._on_system_event(event)
            return
        if event.kind in PROGRESS_KINDS:
            await self.progress(event, now)
            return
        run: RunRecord = await self._store.get_run(event.run_id)
        await self._alert_for_run(event, run)
        await self._update_run_row(event, run, now)

    async def progress(self, event: EventRecord, now: float) -> None:
        """A step of a run: what it does now (:func:`live_now`) goes to the activity at once when its last push is
        :data:`PROGRESS_EVERY_S` old, and waits for :meth:`flush` otherwise, a later step taking its place."""
        if event.run_id in self._others:
            return
        doing: LiveNow | None = live_now(event)
        if doing is None:
            return
        shown: _Row | None = self._rows.get(event.run_id)
        if shown is None:
            run: RunRecord = await self._store.get_run(event.run_id)
            if not follows_live(run):
                self._others.add(run.id)
                return
            # A run the daemon was not told the start of (it started before a restart): it is a row from now on.
            await self._row(run, "working", doing, None)
        elif (
            shown.ended_at is not None
            or shown.state.status == "waiting"
            or (shown.state.kind, shown.state.line) == (doing.kind, doing.line)
        ):
            # An ended row stays as it ended, a waiting one waits for the owner, and the same step is no news.
            return
        else:
            self._rows[event.run_id] = shown.model_copy(
                update={"state": shown.state.model_copy(update={"kind": doing.kind, "line": doing.line})}
            )
        if now - self._told_at >= PROGRESS_EVERY_S:
            await self._tell(_WHEN_IT_SUITS, now)
        else:
            self._due = True

    async def settle(self, now: float) -> None:
        """As the daemon starts: take the runs still at work as rows, so that an activity kept from before goes on
        showing them, and end it when none is, as its rows were of the daemon before and would stand until they went
        stale."""
        for run in await self._store.working_runs():
            if follows_live(run) and run.id not in self._rows:
                status: LiveStatus = "waiting" if run.status == "blocked" else "working"
                await self._row(run, status, WAITING if status == "waiting" else WORKING, None)
        if await self._store.live_activities_of(FLEET_ID):
            await self._tell(_AT_ONCE, now)

    async def flush(self, now: float) -> None:
        """Take off the rows of runs that ended :data:`DISMISS_AFTER_S` ago, send the step that waited its turn once
        the last push is :data:`PROGRESS_EVERY_S` old, and end an activity that waited :data:`OPEN_WAIT_S` for a row
        in vain."""
        gone_rows: list[str] = [
            run_id
            for run_id, row in self._rows.items()
            if row.ended_at is not None and now - row.ended_at >= DISMISS_AFTER_S
        ]
        for run_id in gone_rows:
            del self._rows[run_id]
        ended_rows: bool = await self._end_rows_of_ended_runs(now)
        waited: bool = self._empty_at is not None and now - self._empty_at >= OPEN_WAIT_S
        if waited:
            self._empty_at = None
        end_again: bool = self._end_failed_at is not None and now - self._end_failed_at >= END_RETRY_S
        if gone_rows or waited or (self._due and now - self._told_at >= PROGRESS_EVERY_S):
            await self._tell(_WHEN_IT_SUITS, now)
        elif ended_rows or end_again:
            await self._tell(_AT_ONCE, now)
        if self._rows and now - self._start_checked_at >= START_CHECK_S:
            await self._start_where_none_shows(now)

    async def _end_rows_of_ended_runs(self, now: float) -> bool:
        """Every :data:`CHECK_EVERY_S`, end the rows still at work whose run has ended or is gone (item 1108): a run
        closed by the store alone (the daemon's start, a command's process found gone) or whose end the feed dropped
        stood "Working" until the daemon started again. Whether a row changed."""
        if now - self._checked_at < CHECK_EVERY_S:
            return False
        self._checked_at = now
        changed: bool = False
        for run_id, row in list(self._rows.items()):
            if row.ended_at is not None:
                continue
            try:
                run: RunRecord = await self._store.get_run(run_id)
            except NotFoundError:
                del self._rows[run_id]
                changed = True
                continue
            if run.status in WORKING_STATUSES:
                continue
            ended, last = _ENDED.get(run.status, _ENDED_ELSE)
            await self._row(run, ended, last, run.finished_at or now)
            self._others.discard(run_id)
            log.info("apns_row_ended_late", run_id=run_id, status=run.status)
            changed = True
        return changed


async def _watched(failed: str, work: Awaitable[None], run_id: str | None, kind: str | None) -> None:
    """Do one step of the watch and log its failure, whatever it is: a raw error of the database would otherwise end the
    watch, and no push would go until a restart (item 3880)."""
    try:
        await work
    except DotError as error:
        log.warning(failed, run_id=run_id, kind=kind, error=error.message)
    except Exception as error:
        log.exception(failed, run_id=run_id, kind=kind, error_type=type(error).__name__)


async def watch_apns(watch: ApnsWatch, feed: Subscription, stopping: asyncio.Event) -> None:
    """Send the app what the events of ``feed`` (:data:`APNS_KINDS`) say, until the daemon starts to stop; an event
    that cannot be sent is logged and the next one still goes."""
    try:
        await _watched("apns_settle_failed", watch.settle(time.time()), None, None)
        while not stopping.is_set():
            event: EventRecord | None
            try:
                event = await asyncio.wait_for(feed.queue.get(), _WAIT_S)
            except TimeoutError:
                event = None
            if event is not None:
                await _watched("apns_event_failed", watch.on_event(event, time.time()), event.run_id, event.kind)
            await _watched("apns_flush_failed", watch.flush(time.time()), None, None)
    finally:
        await watch.close()


# A background push goes "when it suits": Apple takes no other priority for one.
_BACKGROUND: PushPriority = "5"


# One calendar ask needs one awake phone. Only wait if no first push was accepted.
WAKE_AGAIN_S: float = 10.0


async def _wake_one(device: ApnsDevice, sender: ApnsSender) -> Literal["accepted", "retry", "failed"]:
    try:
        reply = await sender.send(
            device.environment, device.device_token, "background", _BACKGROUND, addressed(WAKE_PAYLOAD, device.phone_id)
        )
    except ApnsNotSent as error:
        log.warning("apns_wake_failed", phone=device.phone_id, error=error.message)
        return "retry"
    except DotError as error:
        log.warning("apns_wake_failed", phone=device.phone_id, error=error.message)
        return "failed"
    if reply.status in _NOT_TAKEN:
        return "retry"
    return "accepted" if reply.status == _APNS_OK else "failed"


async def _wake_batch(devices: list[ApnsDevice], sender: ApnsSender) -> tuple[int, set[tuple[str, str, str]]]:
    sent: int = 0
    retry: set[tuple[str, str, str]] = set()
    for device in devices:
        outcome = await _wake_one(device, sender)
        if outcome == "accepted":
            sent += 1
        elif outcome == "retry":
            retry.add((device.phone_id, device.device_token, device.environment))
    return sent, retry


async def wake_phones(
    store: Store, sender: ApnsSender, present_within: Callable[[float], Awaitable[str | None]]
) -> int:
    """Wake paired phones to take an ask. Count accepted pushes, not attempted or possibly delivered pushes."""
    sent, retry = await _wake_batch(await store.list_apns_devices(), sender)
    if sent or not retry:
        return sent
    if await present_within(WAKE_AGAIN_S) is not None:
        return 0
    still_paired = [
        device
        for device in await store.list_apns_devices()
        if (device.phone_id, device.device_token, device.environment) in retry
    ]
    # A phone can also arrive while the registrations are being read.
    if not still_paired or await present_within(0) is not None:
        return 0
    accepted, _ = await _wake_batch(still_paired, sender)
    return accepted
