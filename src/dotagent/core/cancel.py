"""Work that must finish, and work that must stop with its run."""

import asyncio
from collections.abc import Awaitable, Coroutine

from dotagent.core.errors import RunCancelled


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


def check_stop(cancel: asyncio.Event, run_id: str) -> None:
    if cancel.is_set():
        raise RunCancelled("the run was stopped", {"run_id": run_id})


async def until_stopped[T](cancel: asyncio.Event, run_id: str, work: Awaitable[T]) -> T:
    """Race work against its owner's Stop and join both tasks before returning."""
    if cancel.is_set():
        if isinstance(work, Coroutine):
            work.close()
        check_stop(cancel, run_id)
    task: asyncio.Future[T] = asyncio.ensure_future(work)
    stopped: asyncio.Task[bool] = asyncio.create_task(cancel.wait())
    racing: set[asyncio.Future[T] | asyncio.Task[bool]] = {task, stopped}
    try:
        await asyncio.wait(racing, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stopped.cancel()
        if not task.done():
            task.cancel()
        try:
            # The request may disconnect while the stopped tool awaits its own cleanup.
            await uncancelled(asyncio.wait(racing))
        finally:
            if not task.cancelled():
                task.exception()  # observed even when the caller's cancellation takes precedence
    check_stop(cancel, run_id)
    return task.result()
