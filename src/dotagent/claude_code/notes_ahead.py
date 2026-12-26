"""The notes of long chats that are being written before they are needed (item 4275).

A chat's Claude Code session that ended a run at ``[providers.claude_code] renew_tokens`` or more is never resumed: its
next run starts a new one from a note of the chat (:mod:`dotagent.claude_code.renew`). The note depends on nothing that
run brings, so it is written as the long one ends (:func:`dotagent.claude_code.renew.write_note_ahead`) and not while
the owner waits. This holds the writings at work, one for each chat, so that the chat's next run waits for one under way
instead of asking for a second, a rewind or a deletion ends the one of its chat, and none outlives the store."""

import asyncio
from collections.abc import Callable, Coroutine

from dotagent.core.logs import get_logger

log = get_logger(__name__)


class NotesAhead:
    """The writings at work in this process, by chat."""

    def __init__(self) -> None:
        self._at_work: dict[str, asyncio.Task[None]] = {}

    def start(self, thread_id: str, write: Callable[[], Coroutine[None, None, None]]) -> None:
        """Begin ``write`` for the chat ``thread_id``, unless one is at work for it."""
        if thread_id in self._at_work:
            return
        task: asyncio.Task[None] = asyncio.create_task(write(), name=f"note-ahead-{thread_id}")
        self._at_work[thread_id] = task

        def ended(done: asyncio.Task[None]) -> None:
            del self._at_work[thread_id]
            if not done.cancelled() and done.exception() is not None:
                # Nobody waits for its outcome: the chat's next run writes the note itself, and fails if it cannot.
                log.error("claude_code_note_ahead_crashed", thread_id=thread_id, exc_info=done.exception())

        task.add_done_callback(ended)

    def chats(self) -> set[str]:
        """The chats a writing is at work for."""
        return set(self._at_work)

    async def settled(self, thread_id: str) -> None:
        """Wait for the writing at work for ``thread_id``, however it ends. A waiter that is cancelled leaves it be."""
        task: asyncio.Task[None] | None = self._at_work.get(thread_id)
        if task is not None:
            await asyncio.wait({task})

    async def drop(self, thread_id: str) -> None:
        """End the writing at work for ``thread_id``, whose chat is cut or gone: it keeps nothing once this returns."""
        task: asyncio.Task[None] | None = self._at_work.get(thread_id)
        if task is not None:
            task.cancel()
            await asyncio.wait({task})

    def stop_all(self) -> None:
        """End every writing at work, as the owner's emergency stop does; it waits for none."""
        for task in self._at_work.values():
            task.cancel()

    async def aclose(self) -> None:
        """End every writing at work, as the runtime closes."""
        self.stop_all()
        if self._at_work:
            await asyncio.wait(set(self._at_work.values()))
