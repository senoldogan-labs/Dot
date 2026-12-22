"""Work that a cancellation must not cut short."""

import asyncio
from collections.abc import Coroutine


async def uncancelled[T](work: Coroutine[object, object, T]) -> T:
    """Run ``work`` to its end even when the caller is cancelled meanwhile (a second stop of a run while its end is
    being recorded), then raise the cancellation (item 116); returns what ``work`` returns."""
    task: asyncio.Task[T] = asyncio.ensure_future(work)
    cancelled: bool = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    return task.result()
