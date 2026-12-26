"""Run events: persisted milestones plus live-only deltas, fanned out to subscribers (SSE, CLI)."""

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from pydantic import JsonValue

from dotagent.core.first_word import RUN_STARTED, mark_run
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.store.db import Store
from dotagent.store.models import EventRecord

# A live-only piece of what a step's model writes: ``kind`` ``text`` or ``thinking``, or ``reset`` to drop both.
DELTA_EVENT: str = "delta"
# Live only: a step's model writes a tool call, or no longer does (item 4008): no word of it, and no call yet.
TOOL_PREPARATION_EVENT: str = "tool_preparation"
# Live only: a step's model call waits for a free place of its provider or for its next try, or no longer does
# (item 3892): ``{"step", "waiting"}`` with a fixed reason or ``None``, and nothing of the call.
MODEL_CALL_WAIT_EVENT: str = "model_call_wait"
# The run id of the events of Dot itself rather than of a run; they are live only.
SYSTEM_RUN_ID: str = "_system"
# The event of Dot itself at a start after the daemon before it did not end cleanly (it was killed, crashed, or ended
# with an error).
DAEMON_RESTARTED_EVENT: str = "daemon_restarted"
# The event of Dot itself once a start serves (item 2303): ``{"seconds": s, "unclean": bool}``, the seconds from the
# start of Dot's code in the process (:data:`dotagent.STARTED_AT`) to the server taking requests.
DAEMON_READY_EVENT: str = "daemon_ready"
# The event of a run put in the queue, which names the run it was queued on behalf of.
RUN_QUEUED_EVENT: str = "run_queued"
RUN_STARTS: frozenset[str] = frozenset({RUN_QUEUED_EVENT, "run_started"})
# A daemon's revision notice and a private, store-only snapshot the loop reads on resume.
THREAD_CHANGED_EVENT: str = "thread_changed"
LOOP_STATE_EVENT: str = "loop_state"
# The stored event of Dot itself at each switch of the owner's free mode (item 2627): :class:`FreeModeSwitched`.
FREE_MODE_SWITCHED_EVENT: str = "free_mode_switched"
# Where a switch of free mode came from (item 2627). ``phone`` is a paired phone's own key, which the guard checked;
# the others are read from the request's headers, which any client writes, so they tell the owner where a switch most
# likely came from and decide nothing.
type FreeModeSource = Literal["phone", "web", "cli", "api"]
_PARENT_KEY: str = "parent_run_id"
_QUEUE_SIZE: int = 2000
# How many of the stored events it published lately a bus keeps in mind (:meth:`EventBus.told`).
_TOLD_KEPT: int = 4096

log = get_logger(__name__)


class DaemonRestarted(FrozenModel):
    """What ``daemon_restarted`` carries: how many runs the daemon before left active, which this start closed."""

    runs_cut_off: int


class FreeModeSwitched(FrozenModel):
    """What ``free_mode_switched`` carries (item 2627): the mode switched to, and where the switch came from."""

    on: bool
    source: FreeModeSource


def free_mode_source(by_phone: bool, origin: str | None, fetch_site: str | None, agent: str) -> FreeModeSource:
    """Where a switch of free mode came from (item 2627): ``phone`` when a paired phone's key made the request
    (``by_phone``, from the guard, whatever the headers say); else ``web`` for a browser's request (an ``Origin`` or a
    ``Sec-Fetch-Site`` header), ``cli`` for curl or wget (by the ``User-Agent``), and ``api`` for any other client."""
    if by_phone:
        return "phone"
    if origin or fetch_site:
        return "web"
    if agent.lower().startswith(("curl/", "wget/")):
        return "cli"
    return "api"


def joins_family(family: set[str], event: EventRecord) -> bool:
    """Whether ``event`` announces a run that was queued on behalf of a run of ``family``."""
    if event.kind != RUN_QUEUED_EVENT:
        return False
    parent: object = event.data.get(_PARENT_KEY)
    return isinstance(parent, str) and parent in family


class Subscription:
    """A bounded queue of events for one listener: those of a single run, or of all runs when ``run_id`` is None, and
    of the kinds in ``kinds``, or of every kind when it is None. A listener that falls behind loses its oldest events
    first; the first loss is logged, and :meth:`without_holes` says which words it lost."""

    def __init__(self, run_id: str | None, kinds: frozenset[str] | None) -> None:
        self.run_id: str | None = run_id
        self.kinds: frozenset[str] | None = kinds
        self.queue: asyncio.Queue[EventRecord] = asyncio.Queue(maxsize=_QUEUE_SIZE)
        self.dropped: int = 0
        # The newest piece of words lost of each run, since :meth:`without_holes` last told of it.
        self._lost_words: dict[str, EventRecord] = {}

    def wants(self, event: EventRecord) -> bool:
        return (self.run_id is None or self.run_id == event.run_id) and (self.kinds is None or event.kind in self.kinds)

    def offer(self, event: EventRecord) -> None:
        if self.queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                oldest: EventRecord = self.queue.get_nowait()
                if oldest.kind == DELTA_EVENT:
                    self._lost_words[oldest.run_id] = oldest
            if self.dropped == 0:
                log.warning(
                    "event_listener_fell_behind",
                    run_id=self.run_id,
                    kinds=None if self.kinds is None else sorted(self.kinds),
                    queue_size=_QUEUE_SIZE,
                )
            self.dropped += 1
        self.queue.put_nowait(event)

    def waiting(self) -> list[EventRecord]:
        """Every event the queue holds now, oldest first, taken out of it: a stream writes what came together in one
        piece (item 2197) rather than waking for each."""
        taken: list[EventRecord] = []
        while not self.queue.empty():
            taken.append(self.queue.get_nowait())
        return taken

    def without_holes(self, taken: EventRecord) -> list[EventRecord]:
        """``taken``, for a reader about to write it. After words were lost it comes with all that waits, led by a
        ``reset`` for each run that lost some and without that run's pieces, so that words are never written on past a
        hole (item 3640). The step's stored event brings them whole."""
        if not self._lost_words:
            return [taken]
        lost, self._lost_words = self._lost_words, {}
        resets: list[EventRecord] = [
            piece.model_copy(update={"data": {**piece.data, "kind": "reset", "text": ""}}) for piece in lost.values()
        ]
        heard: list[EventRecord] = [taken, *self.waiting()]
        return [*resets, *(event for event in heard if event.kind != DELTA_EVENT or event.run_id not in lost)]


class FamilySubscription(Subscription):
    """The events of the runs of ``family`` (a set its follower reads too) and of the runs queued on behalf of one of
    them, which join ``family`` as their ``run_queued`` is published, so that none of their events is passed over: a
    run's stream hears its own runs' events and no other run's deltas (item 2197). With six runs streaming, each
    stream heard six times the deltas it wrote, its queue overflowed, and every loss read the store again."""

    def __init__(self, family: set[str]) -> None:
        super().__init__(None, None)
        self.family: set[str] = family

    def wants(self, event: EventRecord) -> bool:
        if event.run_id in self.family:
            return True
        if joins_family(self.family, event):
            self.family.add(event.run_id)
            return True
        return False


class ThreadSubscription(FamilySubscription):
    """The chat's notices and runs, and the runs they started. A new run joins before its first delta arrives.

    An older command can relay a start without a chat id. Let the reader verify that start against the store;
    unrelated deltas and other events do not get through, even on this compatibility path.
    """

    def __init__(self, thread_id: str, family: set[str]) -> None:
        super().__init__(family)
        self.thread_id: str = thread_id

    def wants(self, event: EventRecord) -> bool:
        if event.kind == THREAD_CHANGED_EVENT:
            return event.data.get("thread_id") == self.thread_id
        if super().wants(event):
            return True
        if event.kind not in RUN_STARTS or event.id <= 0 or event.run_id == SYSTEM_RUN_ID:
            return False
        chat: JsonValue = event.data.get("thread_id")
        if chat == self.thread_id:
            self.family.add(event.run_id)
            return True
        return chat is None


class EventBus:
    """Connector between the agent loop and everything that watches it."""

    def __init__(self, store: Store) -> None:
        self._store: Store = store
        self._subscriptions: set[Subscription] = set()
        # The ids of the stored events published lately, oldest first, and the same as a set to look them up.
        self._told: deque[int] = deque()
        self._told_ids: set[int] = set()
        # Held while a call's line of the conversation is weighed against the run's newest and emitted (item 1976): the
        # calls of a step run at once, and each would else read the lines before any of them was told.
        self.narrating: asyncio.Lock = asyncio.Lock()

    async def emit(self, run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
        """Publish an event. Persisted events get a database id; live-only events use id 0."""
        if persist:
            record: EventRecord = await self._store.add_event(run_id, kind, data)
        else:
            record = EventRecord(id=0, run_id=run_id, ts=time.time(), kind=kind, data=data)
        self.publish(record)
        if kind == RUN_STARTED:
            mark_run(run_id, RUN_STARTED)
        return record

    def publish(self, record: EventRecord) -> None:
        """Offer an event the store already holds, or one only shown live, to those who follow it."""
        if record.kind == LOOP_STATE_EVENT:
            return
        if record.id > 0 and record.id not in self._told_ids:
            if len(self._told) == _TOLD_KEPT:
                self._told_ids.discard(self._told.popleft())
            self._told.append(record.id)
            self._told_ids.add(record.id)
        for subscription in tuple(self._subscriptions):
            if subscription.wants(record):
                subscription.offer(record)

    def watched(self, run_id: str, kind: str) -> bool:
        """Whether anyone follows the live events of ``kind`` of the run: one that costs work is not made for nobody."""
        asked: EventRecord = EventRecord(id=0, run_id=run_id, ts=time.time(), kind=kind, data={})
        return any(subscription.wants(asked) for subscription in self._subscriptions)

    def watched_in_chat(self, run_id: str, kind: str) -> bool:
        """Whether a chat page follows the live events of ``kind`` of the run (:class:`ThreadSubscription`): the sight
        of the chat's live line (item 4304). A voice call following the run to speak its steps, a run's own stream
        and the lists' lifecycle stream are not looking at that line, and do not count."""
        asked: EventRecord = EventRecord(id=0, run_id=run_id, ts=time.time(), kind=kind, data={})
        return any(
            isinstance(subscription, ThreadSubscription) and subscription.wants(asked)
            for subscription in self._subscriptions
        )

    def told(self, event_id: int) -> bool:
        """Whether this bus published the stored event ``event_id`` lately (one of the last ``_TOLD_KEPT``): a process
        that relays the events other processes store passes over those it told already."""
        return event_id in self._told_ids

    @asynccontextmanager
    async def subscribe(self, run_id: str | None) -> AsyncIterator[Subscription]:
        """Every event of ``run_id``, or of all runs when it is None."""
        async with self._listening(Subscription(run_id, None)) as subscription:
            yield subscription

    @asynccontextmanager
    async def subscribe_kinds(self, kinds: frozenset[str]) -> AsyncIterator[Subscription]:
        """The events of all runs whose kind is in ``kinds``: a listener that wants a few kinds is not crowded out of
        its queue by the live text of busy runs."""
        async with self._listening(Subscription(None, kinds)) as subscription:
            yield subscription

    @asynccontextmanager
    async def subscribe_run_kinds(self, run_id: str, kinds: frozenset[str]) -> AsyncIterator[Subscription]:
        """The events of ``run_id`` whose kind is in ``kinds``: a listener of a few kinds of one run is not crowded out
        of its queue by that run's live text."""
        async with self._listening(Subscription(run_id, kinds)) as subscription:
            yield subscription

    @asynccontextmanager
    async def subscribe_family(self, family: set[str]) -> AsyncIterator[Subscription]:
        """The events of the runs in ``family``, which the caller may grow, and of the runs they queue, which join it
        (:class:`FamilySubscription`)."""
        async with self._listening(FamilySubscription(family)) as subscription:
            yield subscription

    @asynccontextmanager
    async def subscribe_thread(self, thread_id: str, family: set[str]) -> AsyncIterator[Subscription]:
        """Only this chat's notices, runs and their helpers (:class:`ThreadSubscription`)."""
        async with self._listening(ThreadSubscription(thread_id, family)) as subscription:
            yield subscription

    @asynccontextmanager
    async def _listening(self, subscription: Subscription) -> AsyncIterator[Subscription]:
        self._subscriptions.add(subscription)
        try:
            yield subscription
        finally:
            self._subscriptions.discard(subscription)
