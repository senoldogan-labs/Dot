"""The stops a start is judged against (item 3722): what was stopped between the moment a start entered the run
manager, or the run before it ended, and the moment its run would start."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class StopMarks:
    """The stops so far: how many emergency stops, the number of the newest stop of a chat, and how many times the
    numbers of the chats' stops were forgotten (item 3102)."""

    emergencies: int
    chats: int
    epoch: int


def stopped_between(entered: StopMarks, now: StopMarks, stopped_at: Mapping[str, int], threads: Sequence[str]) -> bool:
    """Whether a stop came between ``entered`` and ``now`` that holds a start on ``threads`` (its thread and the chat
    that thread is a lane of): any emergency stop, or a stop of one of them, ``stopped_at`` holding the number of the
    newest stop of each. Once those numbers were forgotten they cannot be read, so the start counts as stopped."""
    return (
        now.emergencies != entered.emergencies
        or now.epoch != entered.epoch
        or any(stopped_at.get(thread_id, 0) > entered.chats for thread_id in threads)
    )
