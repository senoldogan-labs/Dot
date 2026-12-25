"""What a restart of Dot cut off in a channel's chat, told once on the channel (items 3880, 4286): the work, the
messages that wait behind it or held for the owner in its chats, and a message the daemon's end came in the middle of.
A run a channel started is not resumed on its own, and its queue is held for the owner, who may be away from the Mac:
without this line nothing tells them."""

from collections.abc import Sequence

from dotagent.agent.resume import cut_by_restart, origin_source
from dotagent.channels.seen import SeenCommand
from dotagent.channels.types import ChannelId
from dotagent.channels.words import Words
from dotagent.core.errors import NotFoundError
from dotagent.core.types import FrozenModel
from dotagent.runtime import Runtime
from dotagent.store.models import QueuedMessage, RunRecord

# The kv key of what a channel was told of and still stands: a cut run's id, ``waiting:<id>`` of its oldest held
# message, or both with a ``+`` between them.
TOLD_KEY: str = "channels.told."
# How many of the chat's newest runs are read for the run a lost message may have started.
_LOOKED: int = 5


class RestartNotice(FrozenModel):
    """The line to send, the cut run it tells of, the value that marks what stands as told, and whether it tells of a
    lost message."""

    text: str
    run_id: str | None
    told: str | None
    lost: bool


def restart_line(words: Words, cut: bool, waiting: int, lost: bool) -> str:
    """One line: that the work was cut off, with how many messages wait, and that a message may not have started."""
    parts: list[str] = []
    if cut or waiting:
        parts.append(words.cut_off if cut else words.waiting_held)
        if waiting:
            parts.append(words.fill(words.cut_waits, count=waiting))
        parts.append(words.cut_continue)
    if lost:
        parts.append(words.lost_message)
    return " ".join(parts)


def came_to_something(
    channel_id: ChannelId, row: SeenCommand, runs: Sequence[RunRecord], queued: Sequence[QueuedMessage]
) -> bool:
    """Whether the message of ``row`` started a run or is queued."""
    return any(run.source == channel_id and run.created_at >= row.at for run in runs) or any(
        message.source == channel_id and message.created_at >= row.at for message in queued
    )


async def _held_queues(
    runtime: Runtime, channel_id: ChannelId, thread_id: str
) -> tuple[list[QueuedMessage], list[QueuedMessage], int]:
    """The queue of the chat ``thread_id``, the channel's messages held for the owner in it and its lanes, and how
    many messages its held queues hold in all (item 4286)."""
    queued: list[QueuedMessage] = []
    held_waiting: list[QueuedMessage] = []
    held_count: int = 0
    for chat_id in [thread_id, *await runtime.store.lanes_of(thread_id)]:
        messages: list[QueuedMessage] = await runtime.store.list_queued(chat_id)
        if chat_id == thread_id:
            queued = messages
        reason: str | None = await runtime.store.queue_hold_reason(chat_id)
        if reason is not None:
            held_count += len(messages)
        if reason == "owner":
            held_waiting += [message for message in messages if message.source == channel_id]
    return queued, held_waiting, held_count


async def restart_notice(
    runtime: Runtime, channel_id: ChannelId, thread_id: str | None, lost: SeenCommand | None, words: Words
) -> RestartNotice | None:
    """What to tell of the chat ``thread_id`` of ``channel_id``, ``None`` when nothing. The work is its newest run, cut
    off by the daemon's end and not gone on with: it came from the channel, or a message of the channel waits behind
    it. With no such work, a message of the channel held for the owner in that chat or one of its lanes is told of, as
    nothing else says it waits: one that was next in line when the daemon ended, or that an earlier stop holds. A
    queue held for a crash goes on with the resumed run and is not told of."""
    runs: list[RunRecord] = []
    queued: list[QueuedMessage] = []
    held_waiting: list[QueuedMessage] = []
    held_count: int = 0
    if thread_id is not None:
        try:
            runs = await runtime.store.list_runs(_LOOKED, thread_id)
        except NotFoundError:
            thread_id = None
        else:
            queued, held_waiting, held_count = await _held_queues(runtime, channel_id, thread_id)
    told_before: set[str] = set((await runtime.store.kv_get(f"{TOLD_KEY}{channel_id}") or "").split("+"))
    # What stands now, told before or not: all of it is in the mark, so that telling one does not forget the other.
    stands: list[str] = []
    cut: str | None = None
    if runs and cut_by_restart(runs[0]):
        waits: bool = any(message.source == channel_id for message in queued)
        if waits or await origin_source(runtime, runs[0]) == channel_id:
            stands.append(runs[0].id)
            cut = None if runs[0].id in told_before else runs[0].id
    waiting: str | None = None
    if held_waiting:
        mark: str = f"waiting:{min(held_waiting, key=lambda message: message.created_at).id}"
        stands.append(mark)
        waiting = None if mark in told_before else mark
    is_lost: bool = lost is not None and not came_to_something(channel_id, lost, runs, queued)
    if cut is None and waiting is None and not is_lost:
        return None
    count: int = held_count if cut is not None else len(held_waiting)
    return RestartNotice(
        text=restart_line(words, cut is not None, count, is_lost),
        run_id=cut,
        told="+".join(stands) or None,
        lost=is_lost,
    )
