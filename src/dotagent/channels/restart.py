"""What a restart of Dot cut off in a channel's chat, told once on the channel (item 3880): the work, the messages that
wait behind it, and a message the daemon's end came in the middle of. A run a channel started is not resumed on its own,
and its queue is held for the owner, who may be away from the Mac: without this line nothing tells them."""

from collections.abc import Sequence

from dotagent.agent.resume import cut_by_restart, origin_source
from dotagent.channels.seen import SeenCommand
from dotagent.channels.types import ChannelId
from dotagent.channels.words import Words
from dotagent.core.errors import NotFoundError
from dotagent.core.types import FrozenModel
from dotagent.runtime import Runtime
from dotagent.store.models import QueuedMessage, RunRecord

# The kv key of the run whose cut-off a channel was last told of.
TOLD_KEY: str = "channels.told."
# How many of the chat's newest runs are read for the run a lost message may have started.
_LOOKED: int = 5


class RestartNotice(FrozenModel):
    """The line to send, the cut run it tells of and whether it tells of a lost message."""

    text: str
    run_id: str | None
    lost: bool


def restart_line(words: Words, cut: bool, waiting: int, lost: bool) -> str:
    """One line: that the work was cut off, with how many messages wait, and that a message may not have started."""
    parts: list[str] = []
    if cut:
        parts.append(words.cut_off)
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


async def restart_notice(
    runtime: Runtime, channel_id: ChannelId, thread_id: str | None, lost: SeenCommand | None, words: Words
) -> RestartNotice | None:
    """What to tell of the chat ``thread_id`` of ``channel_id``, ``None`` when nothing. The work is its newest run, cut
    off by the daemon's end and not gone on with: it came from the channel, or a message of the channel waits behind
    it."""
    runs: list[RunRecord] = []
    queued: list[QueuedMessage] = []
    held: bool = False
    if thread_id is not None:
        try:
            runs = await runtime.store.list_runs(_LOOKED, thread_id)
        except NotFoundError:
            thread_id = None
        else:
            queued = await runtime.store.list_queued(thread_id)
            held = await runtime.store.queue_held(thread_id)
    cut: str | None = None
    if runs and cut_by_restart(runs[0]) and await runtime.store.kv_get(f"{TOLD_KEY}{channel_id}") != runs[0].id:
        waits: bool = any(message.source == channel_id for message in queued)
        if waits or await origin_source(runtime, runs[0]) == channel_id:
            cut = runs[0].id
    is_lost: bool = lost is not None and not came_to_something(channel_id, lost, runs, queued)
    if cut is None and not is_lost:
        return None
    return RestartNotice(
        text=restart_line(words, cut is not None, len(queued) if held else 0, is_lost), run_id=cut, lost=is_lost
    )
