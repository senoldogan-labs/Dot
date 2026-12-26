"""An idle Dot server waits to be told to end (item 4240): it ticks once a second for the ``Date`` header instead of
asking ten times a second whether it should stop, and every way of telling it to end still ends it at once."""

import asyncio
import os
import signal
import socket
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from dotagent.server.daemon import (
    DotServer,
    _DaemonStop,
    _hold_stop_signals,
    _stop_server_on,
    _until_stopped,
    bind_listener,
    running_mark,
    serving_config,
)


async def _started(app: FastAPI, stopping: asyncio.Event) -> tuple[DotServer, asyncio.Task[None], int]:
    listener: socket.socket = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    server: DotServer = DotServer(serving_config(app), stopping)
    serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.01)
    assert server.started
    return server, serving, port


async def test_an_idle_server_ticks_once_a_second_not_ten_times() -> None:
    server, serving, _port = await _started(FastAPI(), asyncio.Event())
    ticks: list[int] = []
    on_tick = server.on_tick

    async def counting(counter: int) -> bool:
        ticks.append(counter)
        return await on_tick(counter)

    server.on_tick = counting  # type: ignore[method-assign]
    try:
        await asyncio.sleep(1.2)
        # One a second, never the old ten; the Date header is written anew at every tenth of uvicorn's counts.
        assert 1 <= len(ticks) <= 2 and all(counter % 10 == 0 for counter in ticks)
    finally:
        server.should_exit = True
        await asyncio.wait_for(serving, 5)


async def test_a_sigterm_ends_the_server_the_way_the_daemon_wires_it() -> None:
    server, serving, _port = await _started(FastAPI(), asyncio.Event())
    stop: asyncio.Event = asyncio.Event()
    async with AsyncExitStack() as cleanup:
        _hold_stop_signals(asyncio.get_running_loop(), stop, cleanup)
        stopper: asyncio.Task[None] = asyncio.create_task(_stop_server_on(stop, server))
        began: float = time.monotonic()
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(serving, 5)
        assert time.monotonic() - began < 0.9
        stopper.cancel()


async def test_a_stop_while_a_page_streams_ends_the_server_at_once() -> None:
    stopping: asyncio.Event = asyncio.Event()

    async def events() -> StreamingResponse:
        async def body() -> AsyncIterator[bytes]:
            yield b": open\n\n"
            await stopping.wait()
            yield b": end\n\n"

        return StreamingResponse(body(), media_type="text/event-stream")

    app: FastAPI = FastAPI()
    app.get("/api/events")(events)
    server, serving, port = await _started(app, stopping)
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write(b"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        await writer.drain()
        data: bytes = b""
        while b": open" not in data:
            data += await asyncio.wait_for(reader.read(1024), timeout=2.0)
        began: float = time.monotonic()
        server.should_exit = True
        await asyncio.wait_for(serving, 5)
        assert time.monotonic() - began < 0.9
        assert stopping.is_set()
    finally:
        writer.close()
        await writer.wait_closed()


async def _start_with(
    stop: _DaemonStop, mark: Path, start: Callable[[], Awaitable[None]], close: Callable[[], Awaitable[None]]
) -> str:
    """A start as the daemon wires it, ``start`` its work and ``close`` what it closes at its end."""
    with running_mark(mark):
        async with _until_stopped(stop) as cleanup:
            cleanup.push_async_callback(close)
            await start()
    return "ended"


async def test_a_stop_ends_a_start_that_hangs_and_the_next_start_sees_a_clean_end(tmp_path: Path) -> None:
    stop, mark, closed = _DaemonStop(), tmp_path / "daemon.running", asyncio.Event()

    async def close() -> None:
        closed.set()

    daemon: asyncio.Task[str] = asyncio.create_task(_start_with(stop, mark, asyncio.Event().wait, close))
    await asyncio.sleep(0.05)
    assert mark.exists()
    os.kill(os.getpid(), signal.SIGTERM)
    assert await asyncio.wait_for(daemon, 5) == "ended"
    assert closed.is_set() and not mark.exists() and daemon.cancelling() == 0


async def test_a_stop_while_a_failed_start_closes_cuts_neither_the_closing_nor_the_error(tmp_path: Path) -> None:
    stop, mark, closed = _DaemonStop(), tmp_path / "daemon.running", asyncio.Event()

    async def fails() -> None:
        await asyncio.sleep(0)
        raise RuntimeError("the store cannot be read")

    async def close() -> None:
        stop.event.set()
        await asyncio.sleep(0.05)
        closed.set()

    with pytest.raises(RuntimeError, match="the store cannot be read"):
        await asyncio.wait_for(_start_with(stop, mark, fails, close), 5)
    assert closed.is_set() and mark.exists(), "a start that failed is no clean end"


async def test_a_stop_once_the_server_stands_and_a_cancel_of_others_are_not_the_starts_to_answer(
    tmp_path: Path,
) -> None:
    stop, mark, went_on = _DaemonStop(), tmp_path / "daemon.running", asyncio.Event()

    async def serves() -> None:
        stop.serving = True
        stop.event.set()
        await asyncio.sleep(0.05)
        went_on.set()
        await asyncio.Event().wait()

    async def close() -> None:
        return None

    daemon: asyncio.Task[str] = asyncio.create_task(_start_with(stop, mark, serves, close))
    await asyncio.wait_for(went_on.wait(), 5)
    daemon.cancel()
    with pytest.raises(asyncio.CancelledError):
        await daemon
