"""Server-sent events: one run with the runs it delegated to, and the lifecycle of all runs.

An event that is stored has the id of its row; the client passes the last id it saw to carry on without a gap or a
repeat. Live-only events (the deltas of a reply being written) have no id.
"""

import asyncio
import base64
import json
import time
from collections import OrderedDict
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Container, Iterable, Mapping
from contextlib import aclosing
from functools import partial
from types import TracebackType
from weakref import ReferenceType, ref

from starlette.responses import StreamingResponse

from dotagent.agent.approvals import QUESTION_LEFT_EVENT
from dotagent.agent.chat_title import CHAT_TITLED_EVENT
from dotagent.agent.gate import HANDBACK_EVENT, TAKEOVER_EVENT
from dotagent.agent.helper_reports import HELPER_RELEASED_EVENT
from dotagent.agent.manager import QUEUE_CHANGED_EVENT, TERMINALS_CHANGED_EVENT
from dotagent.agent.reaction_words import REACTION_ADDED_EVENT, REACTION_REMOVED_EVENT
from dotagent.agent.rewind import CHAT_REWOUND_EVENT, REWIND_RECEIPT_EVENT
from dotagent.browser.types import Frame
from dotagent.core.errors import PhoneError
from dotagent.core.images import EncodedImage, encode_image
from dotagent.core.logs import get_logger
from dotagent.drafts.service import DRAFT_CREATED_EVENT, DRAFT_DECIDED_EVENT
from dotagent.events import (
    LOOP_STATE_EVENT,
    SNAPSHOT_EVENT,
    SNAPSHOT_FAILED_EVENT,
    EventBus,
    Subscription,
    joins_family,
)
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.phone.desk import PhoneDesk
from dotagent.scheduler import SCHEDULE_MISSED_EVENT, SCHEDULE_RUN_ENDED_EVENT, SCHEDULE_STOPPED_EVENT
from dotagent.server.context import ServerContext
from dotagent.server.routes_data import RULES_CHANGED_EVENT
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, RunRecord

SSE_TYPE: str = "text/event-stream"
SSE_HEADERS: dict[str, str] = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
log = get_logger(__name__)

KEEPALIVE: bytes = b": keepalive\n\n"
# The first bytes of every stream (item 709): WebKit (Safari, the iPhone, Dot.app) hands the page an answer only once
# its body begins, so a stream with nothing to say yet, as the lifecycle stream mostly is, read as not connected until
# its first keepalive, 15 s on, and the page said "Reconnecting" for that long after every break.
OPENING: bytes = b": open\n\n"
# Tells a page whose lifecycle stream fell so far behind that events were lost to read again what it shows.
RESYNC: bytes = b"event: resync\ndata: {}\n\n"
# The event of the screencast stream (``GET /runs/{id}/screencast``).
FRAME_EVENT: str = "frame"
CAST_IDLE: bytes = b"event: cast_idle\ndata: {}\n\n"

# What the lifecycle stream carries: the moments a client must refetch its lists for (the Activity sections among them:
# a takeover moves a run between them; a chat's queue and its terminal sessions; the rules), and what the page tells as
# a desktop notification, as the phone hears it (``notify/push.py``): a question a run left, a draft written for the
# owner to send (item 314), a firing a schedule missed, what Dot tells the owner on its
# own (the morning brief and the watchers, items 570 and 571); a chat rewound (item 282); and a draft sent or discarded,
# which may come after its run's stream has ended (item 314); a helper its run let go, which the sidebar's rows say
# (item 2010); and a reaction put on a message of Dot's or taken back
# (item 586), which may come after the run's stream has ended too; and a chat's new title, written by the main model
# some seconds after its first run began (item 2261), which the lists show without a reload. A restart after an
# unexpected stop is pushed only: it happens before any page is back on the stream.
LIFECYCLE_KINDS: frozenset[str] = frozenset(
    {
        "run_queued",
        "run_started",
        "run_finished",
        "approval_requested",
        "approval_decided",
        TAKEOVER_EVENT,
        HANDBACK_EVENT,
        QUEUE_CHANGED_EVENT,
        TERMINALS_CHANGED_EVENT,
        HELPER_RELEASED_EVENT,
        QUESTION_LEFT_EVENT,
        DRAFT_CREATED_EVENT,
        DRAFT_DECIDED_EVENT,
        SCHEDULE_MISSED_EVENT,
        SCHEDULE_STOPPED_EVENT,
        SCHEDULE_RUN_ENDED_EVENT,
        OWNER_TOLD_EVENT,
        RULES_CHANGED_EVENT,
        CHAT_REWOUND_EVENT,
        CHAT_TITLED_EVENT,
        REACTION_ADDED_EVENT,
        REACTION_REMOVED_EVENT,
        SNAPSHOT_EVENT,
        SNAPSHOT_FAILED_EVENT,
    }
)

_PAGE: int = 500
_KEEPALIVE_S: float = 15.0
# How long a stream waits after an event for the next before it writes a keepalive (item 859): WebKit (Safari, the
# iPhone, Dot.app) hands the page the first of a few writes that come close together and holds the rest until the next
# write. A run that asks writes its policy line and its card a moment apart and then waits for the owner: the card came
# with the next keepalive, 15 s on, as if the chat had not asked. The keepalive a quarter of a second after the last
# event hands it over. Both are counted from the stream's own last write: a run's stream hears every run's events,
# and another run streaming its words must not put them off.
FLUSH_S: float = 0.25
_FINISHED: str = "run_finished"


def resume_after(after: int, last_event_id: str | None) -> int:
    """The event id a stream goes on after: the later of the ``after`` the client asked for and the ``Last-Event-ID`` it
    sent (item 1352), which a client that reconnects an event stream by the standard sends and a native client
    sends beside ``after``. A header that is not a plain number is no id (the stream is not refused for it)."""
    sent: str = "" if last_event_id is None else last_event_id.strip()
    return max(after, int(sent)) if sent.isascii() and sent.isdigit() and len(sent) <= 18 else after


# Every subscriber sees the same record object on a publish. An identity key also distinguishes id-0 deltas;
# a weak reference keeps the encoded frame only while a reader or queue still holds that event.
_FRAMES: dict[int, tuple[ReferenceType[EventRecord], bytes]] = {}


def encode_event(event: EventRecord) -> bytes:
    """One server-sent event frame, serialized once for the subscribers that share this record."""
    key: int = id(event)
    cached: tuple[ReferenceType[EventRecord], bytes] | None = _FRAMES.get(key)
    if cached is not None and cached[0]() is event:
        return cached[1]

    def forget(_dead: ReferenceType[EventRecord]) -> None:
        _FRAMES.pop(key, None)

    identifier: str = f"id: {event.id}\n" if event.id > 0 else ""
    frame: bytes = f"{identifier}event: {event.kind}\ndata: {event.model_dump_json()}\n\n".encode()
    _FRAMES[key] = (ref(event, forget), frame)
    return frame


def encode_frame(frame: Frame) -> bytes:
    """One screencast frame as a server-sent event: the address of the tab and the JPEG, base64."""
    data: str = json.dumps({"url": frame.url, "jpeg_b64": base64.b64encode(frame.data).decode()})
    return f"event: {FRAME_EVENT}\ndata: {data}\n\n".encode()


def _screencast_going(ctx: ServerContext, run_id: str) -> bool:
    """Whether ``run_id`` is active in this daemon and the daemon is not stopping."""
    return not ctx.stopping.is_set() and run_id in ctx.manager.active_run_ids()


def _held_phone(phone: PhoneDesk | None, run_id: str) -> PhoneDesk | None:
    """``phone`` while ``run_id`` holds it, else ``None``."""
    return phone if phone is not None and phone.handover.holder(run_id) is not None else None


def _phone_chunk_showing(chunk: bytes, *, showing: bool) -> bool:
    """Whether a cast frame is showing after ``phone_frames`` yields ``chunk``."""
    return showing or chunk != KEEPALIVE


def _browser_cast_chunk(frame: Frame | None, *, has_tab: bool, showing: bool) -> tuple[bytes, bool]:
    """The event chunk for one browser screencast tick and whether a frame is now showing."""
    if not has_tab:
        return (CAST_IDLE if showing else KEEPALIVE), False
    if frame is None:
        return KEEPALIVE, showing
    return encode_frame(frame), True


async def follow_screencast(ctx: ServerContext, run_id: str) -> AsyncIterator[bytes]:
    """The frames of the run's browser tab while the run is active and the client reads them; nothing is cast while
    nobody reads. Ends when the run is over or the daemon starts to stop. The browser is the daemon's, the one the run
    works in, so that the picture and the input from the screen (item 470) come from the same page. While the run holds
    the owner's iPhone (item 2334) the frames are the phone's instead (:func:`phone_frames`), and the browser's again
    once it gave the phone back. The existing keep-alive tick also lets the cast signal when its last page closes,
    without ending the stream: a page opened later can send frames on the same connection."""
    run: RunRecord = await ctx.runtime.store.get_run(run_id)
    phone: PhoneDesk | None = ctx.runtime.phone
    showing: bool = False
    while _screencast_going(ctx, run_id):
        if (held := _held_phone(phone, run_id)) is not None:
            async for chunk in phone_frames(held, run_id, partial(_screencast_going, ctx, run_id)):
                showing = _phone_chunk_showing(chunk, showing=showing)
                yield chunk
            continue
        async with aclosing(ctx.runtime.browser.screencast(run.thread_id)) as frames:
            async for frame in frames:
                if not _screencast_going(ctx, run_id):
                    return
                if frame is None and _held_phone(phone, run_id) is not None:
                    break
                chunk, showing = _browser_cast_chunk(
                    frame,
                    has_tab=ctx.runtime.browser.has_cast_tab(run.thread_id),
                    showing=showing,
                )
                yield chunk
            else:
                return


# The live view of the phone: about two pictures a second, each scaled to this many pixels on its longest side.
_PHONE_FRAME_S: float = 0.5
_PHONE_FRAME_EDGE: int = 1280
_PHONE_FRAME_QUALITY: int = 70


async def phone_frames(phone: PhoneDesk, run_id: str, going: Callable[[], bool]) -> AsyncIterator[bytes]:
    """The phone's screen as frames while ``run_id`` holds it and ``going`` says the stream goes on: a picture the desk
    gives (:meth:`PhoneDesk.frame`, none of a secrets app or Dot's own, and none once the owner took the phone back) as
    a JPEG with the address ``iphone://<bundle>``, else a keepalive. A phone that does not answer is a keepalive too."""
    while going() and phone.handover.holder(run_id) is not None:
        try:
            shot: tuple[bytes, str] | None = await phone.frame(run_id)
        except PhoneError as error:
            log.info("phone_frame_failed", run_id=run_id, error=error.message)
            shot = None
        if shot is None:
            yield KEEPALIVE
        else:
            picture, bundle = shot
            jpeg: EncodedImage = await asyncio.to_thread(encode_image, picture, _PHONE_FRAME_EDGE, _PHONE_FRAME_QUALITY)
            yield encode_frame(Frame(url=f"iphone://{bundle}", data=base64.b64decode(jpeg.image.data_b64)))
        await asyncio.sleep(_PHONE_FRAME_S)


# The events no page draws, kept out of what a page reads of a run (item 1170): the loop's snapshot, the whole context
# of a step (100 to 330 KB a run on the owner's Dot), which only the loop reads back, from the store, and a rewind's
# receipt (item 3073), which only a repeated rewind reads back.
UNREAD_BY_PAGES: tuple[str, ...] = (LOOP_STATE_EVENT, REWIND_RECEIPT_EVENT)


async def stored_events(
    store: Store, run_ids: Iterable[str], after: int, newest: Mapping[str, int] | None = None
) -> list[EventRecord]:
    """The stored events of the runs after id ``after`` a page reads (not :data:`UNREAD_BY_PAGES`), in the order they
    happened. With ``newest`` (the newest id sent of each run), a run is read from there (item 1313,
    :func:`reread_after`), a run not in it from ``after``."""
    found: list[EventRecord] = []
    for run_id in sorted(run_ids):
        cursor: int = reread_after(after, newest[run_id]) if newest is not None and run_id in newest else after
        while True:
            page: list[EventRecord] = await store.list_events_without(run_id, cursor, _PAGE, UNREAD_BY_PAGES)
            found.extend(page)
            if len(page) < _PAGE:
                break
            cursor = page[-1].id
    return sorted(found, key=lambda event: event.id)


# How far behind the newest id a stream has sent of a run it reads the store again after a drop (item 1313): two events
# stored at once may be told to the bus in the other order, so one of them can be lost in the queue while one after it
# was sent. A few ids is room for that; the ones read twice are passed over by :class:`SentEvents`.
_REREAD_SLACK: int = 64


def reread_after(after: int, newest: int) -> int:
    """The id a stream reads one run's stored events from again, after a drop: the newest event it sent of that run
    (less :data:`_REREAD_SLACK`) or the id the client asked from, whichever is later, so that a long run's whole history
    is not read and passed over at every drop (item 1313). The cursor is the run's own: event ids are one order for
    every run, but the events of a run a ``dotx`` command drives reach the bus late (``RunManager.relay_elsewhere``), so
    the newest id sent of another run says nothing of what this one has lost."""
    return max(after, newest - _REREAD_SLACK)


_SENT_KEPT: int = 8192


class SentEvents:
    """Recently sent ids and the newest id of each run. After an unusually large replay, the client can see an old
    duplicate: never assume every id smaller than a run's newest was sent, since the relay may deliver one late.
    """

    def __init__(self) -> None:
        self.ids: OrderedDict[int, None] = OrderedDict()
        self.newest: dict[str, int] = {}

    def __contains__(self, event_id: object) -> bool:
        return event_id in self.ids

    def add(self, event: EventRecord) -> None:
        self.ids[event.id] = None
        if len(self.ids) > _SENT_KEPT:
            self.ids.popitem(last=False)
        self.newest[event.run_id] = max(event.id, self.newest.get(event.run_id, 0))


async def _widen(store: Store, family: set[str]) -> None:
    """Add the runs that the family's runs delegated to."""
    for member in tuple(family):
        family.update(child.id for child in await store.list_child_runs(member))


class EventReader:
    """A stream reader shares one shutdown waiter across all its idle reads, and doesn't schedule a task to take
    an event already waiting in its queue.
    """

    def __init__(self, queue: asyncio.Queue[EventRecord], stopping: asyncio.Event) -> None:
        self.queue: asyncio.Queue[EventRecord] = queue
        self.stopping: asyncio.Event = stopping
        self.stopper: asyncio.Task[bool] | None = None

    async def __aenter__(self) -> "EventReader":
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, trace: TracebackType | None
    ) -> None:
        if self.stopper is not None:
            self.stopper.cancel()
            await asyncio.wait({self.stopper})

    async def next_event(self, timeout_s: float = _KEEPALIVE_S) -> EventRecord | None:
        """The next event, or ``None`` at the keepalive deadline or shutdown."""
        if self.stopping.is_set():
            return None
        try:
            return self.queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
        if timeout_s <= 0:
            return None
        if self.stopper is None:
            self.stopper = asyncio.create_task(self.stopping.wait())
        getter: asyncio.Task[EventRecord] = asyncio.create_task(self.queue.get())
        try:
            await asyncio.wait({getter, self.stopper}, timeout=timeout_s, return_when=asyncio.FIRST_COMPLETED)
            return getter.result() if getter.done() else None
        finally:
            getter.cancel()
            await asyncio.wait({getter})


async def _opened(body: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    try:
        yield OPENING
        async for chunk in body:
            yield chunk
    finally:
        # A client can disconnect while a chunk is being sent rather than while waiting for the next one.
        # Close the producer then too, so its subscriptions and phone-presence registration end.
        if isinstance(body, AsyncGenerator):
            await body.aclose()


def event_stream(body: AsyncIterator[bytes]) -> StreamingResponse:
    """The answer of an event stream: ``body`` after an opening comment that every browser hands the page at once."""
    return StreamingResponse(_opened(body), media_type=SSE_TYPE, headers=SSE_HEADERS)


def _is_run_end(event: EventRecord, run_id: str) -> bool:
    """Whether ``event`` marks the end of ``run_id`` itself rather than of a run it delegated to."""
    return event.kind == _FINISHED and event.run_id == run_id


def _replay_events(
    read: Iterable[EventRecord],
    sent: Container[int],
    run_id: str,
    *,
    upto_end: bool,
) -> tuple[list[EventRecord], bool]:
    """Unseen stored events in id order (up to ``run_id``'s first finish when ``upto_end`` is set), and whether
    ``run_id``'s finish is among them."""
    fresh: list[EventRecord] = sorted((event for event in read if event.id not in sent), key=lambda event: event.id)
    for at, event in enumerate(fresh):
        if _is_run_end(event, run_id):
            return (fresh[: at + 1] if upto_end else fresh), True
    return fresh, False


def _read_timeout(now: float, *, written: float, owed: bool) -> float:
    """Seconds until the next flush keepalive (when ``owed``) or idle keepalive, clamped to zero."""
    due: float = (FLUSH_S if owed else _KEEPALIVE_S) - (now - written)
    return max(0.0, due)


def _run_is_going(ctx: ServerContext, run_id: str) -> bool:
    """Whether ``run_id`` is still active in this daemon or relayed from another ``dotx`` process."""
    return run_id in ctx.manager.active_run_ids() or run_id in ctx.manager.elsewhere_run_ids()


async def _stored_frames(
    store: Store,
    family: set[str],
    sent: SentEvents,
    run_id: str,
    after: int,
    *,
    upto_end: bool,
) -> tuple[bytes, bool]:
    """The frames of the stored events that have not gone out yet (with ``upto_end``, those up to the run's end), in
    one piece, and whether the end is among them. One piece, not a write for each: WebKit (Safari, the iPhone, Dot.app)
    took the first frames of such a burst of writes and then handed the page nothing more until the next keepalive, 15 s
    on, so that a chat at work opened without its steps on about every other try (item 716)."""
    await _widen(store, family)
    # Each run is read from the newest event sent of its own; one that joined only now (its start was one of the
    # events lost) has none, and is read from where the page asked, as its events may be older than any.
    read: list[EventRecord] = await stored_events(store, family, after, sent.newest)
    told, ended = _replay_events(read, sent, run_id, upto_end=upto_end)
    for event in told:
        sent.add(event)
    return b"".join(encode_event(event) for event in told), ended


def _live_event_frame(event: EventRecord, family: set[str], sent: SentEvents) -> bytes | None:
    """The frame of an event from the subscription, or ``None`` for one that is not for this client."""
    if event.kind in UNREAD_BY_PAGES:
        return None
    if event.run_id not in family:
        if not joins_family(family, event):
            return None
        family.add(event.run_id)
    if event.id > 0:
        if event.id in sent:
            return None
        sent.add(event)
    return encode_event(event)


def _batch_frames(
    batch: Iterable[EventRecord],
    run_id: str,
    family: set[str],
    sent: SentEvents,
    prefix: bytes = b"",
) -> tuple[bytes, bool]:
    """Encode ``batch`` in the order heard after ``prefix``, stopping at ``run_id``'s finish."""
    pieces: list[bytes] = [prefix] if prefix else []
    finished: bool = False
    for event in batch:
        pending: bytes | None = _live_event_frame(event, family, sent)
        if pending is not None:
            pieces.append(pending)
        if _is_run_end(event, run_id):
            finished = True
            break
    return b"".join(pieces), finished


async def _next_batch_frames(
    store: Store,
    feed: Subscription,
    incoming: EventRecord,
    run_id: str,
    after: int,
    family: set[str],
    sent: SentEvents,
    dropped: int,
) -> tuple[bytes, int, bool]:
    """Write ``incoming`` and whatever is waiting with it in one piece, catching up from ``store`` first when the
    subscription dropped events (item 2197)."""
    batch: list[EventRecord] = [*feed.without_holes(incoming), *feed.waiting()]
    replayed: bytes = b""
    if feed.dropped != dropped:
        dropped = feed.dropped
        replayed, _ = await _stored_frames(store, family, sent, run_id, after, upto_end=False)
    chunk, finished = _batch_frames(batch, run_id, family, sent, replayed)
    return chunk, dropped, finished


async def follow_run(ctx: ServerContext, run_id: str, after: int, stored_only: bool = False) -> AsyncIterator[bytes]:
    """The events of ``run_id`` and of the runs it delegated to: the stored ones after ``after``, then live ones, those
    of a run a ``dotx`` command drives as the daemon relays them (``RunManager.relay_elsewhere``).

    Ends after the run's last event, immediately when the run is over already, and when the daemon starts to stop; with
    ``stored_only``, after the events stored when it was asked for (item 734): the page of a run at work reads them
    whole, draws them, puts the run's record over them and follows the stream on from the last one, as it does for a
    run that is over.
    """
    store: Store = ctx.runtime.store
    family: set[str] = {run_id}
    sent: SentEvents = SentEvents()
    async with ctx.runtime.bus.subscribe_family(family) as feed, EventReader(feed.queue, ctx.stopping) as reader:
        frames, ended = await _stored_frames(store, family, sent, run_id, after, upto_end=True)
        if frames:
            yield frames
        if ended or stored_only:
            return
        dropped: int = 0
        owed: bool = False
        written: float = time.monotonic()
        while _run_is_going(ctx, run_id):
            timeout_s: float = _read_timeout(time.monotonic(), written=written, owed=owed)
            incoming: EventRecord | None = await reader.next_event(timeout_s)
            if incoming is None:
                if ctx.stopping.is_set():
                    return
                owed, written = False, time.monotonic()
                yield KEEPALIVE
                continue
            chunk, dropped, finished = await _next_batch_frames(
                store,
                feed,
                incoming,
                run_id,
                after,
                family,
                sent,
                dropped,
            )
            if chunk:
                owed, written = True, time.monotonic()
                yield chunk
            if finished:
                return
        # The run is over; whatever it stored since is still in the database.
        frames, _ = await _stored_frames(store, family, sent, run_id, after, upto_end=False)
        if frames:
            yield frames


async def follow_lifecycle(bus: EventBus, stopping: asyncio.Event) -> AsyncIterator[bytes]:
    """The moments at which the runs and approvals of any run change; clients refetch what they show. A client that
    fell so far behind that events were lost is told to read everything again (``resync``), since this stream replays
    nothing. Ends when the daemon starts to stop."""
    async with bus.subscribe_kinds(LIFECYCLE_KINDS) as feed, EventReader(feed.queue, stopping) as reader:
        dropped: int = 0
        owed: bool = False
        while True:
            event: EventRecord | None = await reader.next_event(FLUSH_S if owed else _KEEPALIVE_S)
            if feed.dropped != dropped:
                dropped = feed.dropped
                yield RESYNC
            if event is None:
                if stopping.is_set():
                    return
                owed = False
                yield KEEPALIVE
            else:
                owed = True
                yield encode_event(event)
